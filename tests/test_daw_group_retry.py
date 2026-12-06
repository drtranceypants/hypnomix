"""group_create retry: check group_list before retrying so a timed-out call that succeeded never makes a second group."""
import unittest

from tests.test_daw_keys import TRACKS, run_js

HARNESS = TRACKS + r"""
/* support input:checked and value on the stand-in DOM */
var _origQsa = El.prototype.querySelectorAll;
El.prototype.querySelectorAll = function (sel) {
  if (sel === 'input:checked') return this.all(function (k) { return k.tag === 'input' && k.checked; });
  return _origQsa.call(this, sel);
};
var _origSetAttr = El.prototype.setAttribute;
El.prototype.setAttribute = function (k, v) {
  _origSetAttr.call(this, k, v);
  if (k === 'value') this.value = String(v);
};

var mcpLog = [], calls = [];
HX.log = function (kind, msg) { mcpLog.push(kind + ':' + msg); };
HX.loadFromEngine = function () { return Promise.resolve(); };
HX.confirm = function (title, body) {
  var inp = body.querySelector('input');
  if (inp) inp.value = 'Drums';
  return Promise.resolve(true);
};
"""


class GroupCreateRetry(unittest.TestCase):
    FILES = ["store.js", "groups.js"]

    def test_timeout_after_engine_created_group_makes_only_one_group(self):
        r = run_js(self, HARNESS + r"""
var groups = [];
var nextId = 1;
var firstCreate = true;
HX.mcp.call = function (name, args) {
  calls.push(name);
  if (name === 'group_create') {
    var g = {
      groupId: 'G' + (nextId++),
      name: args.name,
      busId: 'bus' + nextId,
      members: (args.track_ids || []).map(function (id) { return { trackId: id }; })
    };
    groups.push(g);
    if (firstCreate) {
      firstCreate = false;
      return Promise.reject(new Error('timed out after 4000 ms'));
    }
    return Promise.resolve({ group: g });
  }
  if (name === 'group_list') {
    return Promise.resolve({ groups: groups.slice() });
  }
  if (name === 'group_add') {
    var tgt = groups.filter(function (x) { return x.groupId === args.group_id; })[0];
    if (tgt) (args.track_ids || []).forEach(function (id) { tgt.members.push({ trackId: id }); });
    return Promise.resolve({ group: tgt });
  }
  return Promise.resolve({});
};

HX.groups.create(['a', 'b']).then(function () {
  var createLogs = mcpLog.filter(function (x) { return x.indexOf('mcp:group_create ') === 0; });
  print(JSON.stringify({
    calls: calls,
    groupCount: groups.length,
    members: groups[0] ? groups[0].members.map(function (m) { return m.trackId; }) : [],
    createLogs: createLogs.length,
    historyLen: HX.S.history.length,
    toasts: toasts
  }));
});
""", self.FILES)
        self.assertEqual(r["groupCount"], 1, f"expected 1 group, got {r}")
        self.assertEqual(sorted(r["members"]), ["a", "b"])
        self.assertEqual(r["calls"].count("group_create"), 1, f"should not retry group_create: {r['calls']}")
        self.assertIn("group_list", r["calls"])
        self.assertEqual(r["createLogs"], 1)
        self.assertEqual(r["historyLen"], 0)

    def test_timeout_when_engine_made_nothing_checks_list_then_retries_once(self):
        r = run_js(self, HARNESS + r"""
var groups = [];
var nextId = 1;
var firstCreate = true;
HX.mcp.call = function (name, args) {
  calls.push(name);
  if (name === 'group_create') {
    if (firstCreate) {
      firstCreate = false;
      return Promise.reject(new Error('timed out after 4000 ms'));
    }
    var g = {
      groupId: 'G' + (nextId++),
      name: args.name,
      busId: 'bus' + nextId,
      members: (args.track_ids || []).map(function (id) { return { trackId: id }; })
    };
    groups.push(g);
    return Promise.resolve({ group: g });
  }
  if (name === 'group_list') {
    return Promise.resolve({ groups: groups.slice() });
  }
  if (name === 'group_add') {
    var tgt = groups.filter(function (x) { return x.groupId === args.group_id; })[0];
    if (tgt) (args.track_ids || []).forEach(function (id) { tgt.members.push({ trackId: id }); });
    return Promise.resolve({ group: tgt });
  }
  return Promise.resolve({});
};

HX.groups.create(['a', 'b']).then(function () {
  print(JSON.stringify({
    calls: calls,
    groupCount: groups.length,
    members: groups[0] ? groups[0].members.map(function (m) { return m.trackId; }) : [],
    toasts: toasts
  }));
});
""", self.FILES)
        self.assertIn("group_list", r["calls"], f"must check group_list before retrying: {r['calls']}")
        first_list = r["calls"].index("group_list")
        second_create = r["calls"].index("group_create", 1)
        self.assertLess(first_list, second_create, f"group_list must precede retry: {r['calls']}")
        self.assertEqual(r["groupCount"], 1, f"expected 1 group after retry, got {r}")
        self.assertEqual(sorted(r["members"]), ["a", "b"])

    def test_same_name_with_other_members_does_not_merge_silently(self):
        r = run_js(self, HARNESS + r"""
var groups = [{ groupId: 'G0', name: 'Drums', busId: 'bus0', members: [{ trackId: 'c' }] }];
HX.mcp.call = function (name, args) {
  calls.push(name);
  if (name === 'group_create') return Promise.reject(new Error('timed out after 4000 ms'));
  if (name === 'group_list') return Promise.resolve({ groups: groups.slice() });
  return Promise.resolve({});
};

HX.groups.create(['a', 'b']).then(function () {
  print(JSON.stringify({
    calls: calls,
    groupCount: groups.length,
    members: groups[0].members.map(function (m) { return m.trackId; }),
    toasts: toasts
  }));
});
""", self.FILES)
        self.assertEqual(r["groupCount"], 1)
        self.assertEqual(r["members"], ["c"])
        self.assertEqual(r["calls"].count("group_create"), 1)
        self.assertNotIn("group_add", r["calls"])
        self.assertTrue(r["toasts"], "expected a plain-sentence toast")
        self.assertIn("Drums", r["toasts"][-1])


    def test_members_sit_together_under_the_bus_and_slow_calls_keep_40s(self):
        r = run_js(self, HARNESS + r"""
/* a group of Drums (a) and Keys (c): Bass (b) between them must not look grouped */
var groups = [];
var opts = {};
HX.S.session.returns.push(trk('bus1', 'Grp'));
HX.S.session.returns[1].kind = 'bus';
HX.S.session.returns[1].color = '#123456'; HX.S.session.tracks[0].color = '#e05a54';
HX.mcp.connected = true;
HX.mcp.has = function () { return true; };
HX.liveEngine = HX.liveEngine || {};
HX.liveEngine.quiet = function (name) { calls.push('read:' + name); return Promise.resolve({ groups: groups.slice() }); };
HX.mcp.call = function (name, args, o) {
  calls.push(name); opts[name] = o || null;
  if (name === 'group_create') {
    if (!groups.length) { groups.push({ groupId: 'G1', name: args.name, busId: 'bus1', members: [{ trackId: 'a' }, { trackId: 'c' }] }); return Promise.reject(new Error('timed out')); }
  }
  if (name === 'group_list') return Promise.resolve({ groups: groups.slice() });
  return Promise.resolve({ group: groups[0] });
};
HX.groups.create(['a', 'c']).then(function () {
  print(JSON.stringify({ order: HX.S.session.tracks.map(function (t) { return t.id; }), calls: calls, opts: opts, busColor: HX.track('bus1').color }));
});
""", self.FILES)
        self.assertEqual(r["order"], ["bus1", "a", "c", "b", "d"])
        self.assertIsNone(r["opts"]["group_create"])           # SLOW_MS (40 s) applies: never a shorter wait
        self.assertEqual(r["opts"]["group_list"]["timeoutMs"], 15000)
        self.assertIn("read:group_list", r["calls"])            # read again at once after the group is made
        self.assertEqual(r["busColor"], "#e05a54")              # the bus wears its first track's colour


if __name__ == "__main__":
    unittest.main()
