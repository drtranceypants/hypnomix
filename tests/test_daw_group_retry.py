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


if __name__ == "__main__":
    unittest.main()
