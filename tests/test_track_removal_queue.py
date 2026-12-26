"""Two tracks taken out of the engine at the same moment could bring it down. js/mcp.js, the one door every engine call
goes through, sends the second removal after the answer to the first, whoever asks; other calls are not held up."""
import unittest

from tests import _pagejs


class OneRemovalAtATime(unittest.TestCase):
    def test_the_second_waits_for_the_first_and_a_refusal_does_not_stop_it(self):
        r = _pagejs.run(self, r"""
const fs = require('fs'), path = require('path');
run(async () => {
  const src = fs.readFileSync(path.join(process.env.HX_JS, 'mcp.js'), 'utf8');
  const cut = (from, to) => { const a = src.indexOf(from); return src.slice(a, src.indexOf(to, a)); };
  const gate = new Function(cut('let removing = Promise.resolve();', 'const out = new Map();') + 'return oneRemovalAtATime;')();
  const log = [], waiting = {};
  const send = (id) => () => { log.push('sent ' + id); return new Promise((ok, no) => { waiting[id] = { ok, no }; }); };
  const tick = () => new Promise((ok) => setTimeout(ok, 0));
  const a = gate('track_remove', send('a')).catch((e) => 'refused ' + e.message), b = gate('track_remove', send('b')), c = gate('tracks_list', send('c'));
  await tick(); const first = log.slice();
  waiting.a.no(new Error('no such track')); const answer = await a; await tick(); const then = log.slice();
  waiting.b.ok('gone'); waiting.c.ok('list');
  out({ first, answer, then, b: await b, c: await c, used: /oneRemovalAtATime\(name, \(\) => mcp\.rpc\('tools\/call'/.test(src) });
});
""".replace("process.env.HX_JS", repr(_pagejs.DAW_JS.as_posix())))
        self.assertEqual(r["first"], ["sent c", "sent a"] if r["first"][0] == "sent c" else ["sent a", "sent c"])
        self.assertEqual(r["answer"], "refused no such track")
        self.assertEqual(r["then"][-1], "sent b")
        self.assertEqual([r["b"], r["c"], r["used"]], ["gone", "list", True])


if __name__ == "__main__":
    unittest.main()
