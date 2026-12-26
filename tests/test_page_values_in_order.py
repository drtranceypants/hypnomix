"""A fader, pan, send or knob that is dragged sends many values. The engine answers requests side by side, so two that
are out together can be written in the wrong order: the page showed -3.9 dB and the song kept -3.1. js/mcp.js keeps one
request per control out at a time and sends the newest value last. Here the stand-in engine writes what comes together
in the wrong order, as the real one can."""
import json
import unittest

from tests.test_daw_note_chance_engine_scale import ROOT, node

PAGE = f"""
const fs = require('fs');
global.window = global;
global.location = {{ protocol: 'http:', port: '8765' }};
global.performance = {{ now: () => 0 }};
global.HX = {{ log() {{}}, on() {{}}, emit() {{}} }};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/mcp.js'))}, 'utf8'));
const song = {{}}, sent = []; let out = 0, fail = null;
HX.mcp.rpc = (method, p) => new Promise((ok, no) => {{
  const a = p.arguments, v = a.db !== undefined ? a.db : a.value;
  sent.push([p.name, a.id, v]);
  setTimeout(() => {{ out--; if (fail === v) return no(new Error('refused')); song[a.id] = v; ok({{ structuredContent: {{ id: a.id, db: v }} }}); }}, 12 - 4 * out++);
}});
const set = (id, db) => HX.mcp.call('track_set_fader_db', {{ id, db }}, {{ quiet: true }});
"""


class ValuesInOrder(unittest.TestCase):
    def test_the_last_value_of_a_drag_is_the_one_the_song_keeps(self):
        r = node(PAGE + """
(async () => {
  const a = await Promise.all([set('bass', -1), set('bass', -2), set('bass', -3), set('keys', -9)]);
  await set('bass', -4);
  console.log(JSON.stringify({ song, sent, answers: a.map((x) => x.db) }));
})();""")
        self.assertEqual(r["song"], {"bass": -4, "keys": -9})
        self.assertEqual([v for _, i, v in r["sent"] if i == "bass"], [-1, -3, -4], "a value that was passed by is not sent")
        self.assertEqual([v for _, i, v in r["sent"]][:2], [-1, -9], "another track does not wait")
        self.assertEqual(r["answers"], [-1, -2, -3, -9])   # nobody is told that the engine took another value

    def test_a_refused_value_is_said_and_the_next_one_still_goes(self):
        r = node(PAGE + """
(async () => {
  fail = -1;
  const say = (p) => p.then((x) => x.db, (e) => e.message);
  const a = await Promise.all([say(set('bass', -1)), say(set('bass', -2))]);
  fail = -6;
  const b = await Promise.all([say(set('bass', -4)), say(set('bass', -5)), say(set('bass', -6))]);
  console.log(JSON.stringify({ a, b, song }));
})();""")
        self.assertEqual(r["a"], ["refused", -2])
        self.assertEqual(r["b"], [-4, "refused", "refused"])
        self.assertEqual(r["song"], {"bass": -4})


if __name__ == "__main__":
    unittest.main()
