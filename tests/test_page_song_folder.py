"""The folder of the open song (HX.songParts.folder), asked by everything on the page that needs it. A song that was opened
again says only where its file is (`session.path`), so what read `session.dir` or `session.folder` got nothing. And the
starters of the template dialog, which make a new song beside the open one with their own tracks. Run in node."""
import unittest

from tests import _pagejs

SETUP = """
P.load(['util.js', 'store.js', 'timemap.js', 'tempogrid.js', 'song_parts.js']);
const song = (more) => Object.assign({ name: 'Song', tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, meter: [4, 4] }, more);
HX.S.session = song({ path: '/music/Song/Song.ardour' });
"""


class FolderTests(unittest.TestCase):
    def test_the_folder_is_known_whatever_the_song_says_about_itself(self):
        r = _pagejs.run(self, SETUP + r"""
run(async () => {
  const f = (sess, more) => { HX.userMock = false; HX.engineSessionPath = ''; HX.engineState = null; Object.assign(HX, more || {}); HX.S.session = song(sess); return HX.songParts.folder(); };
  out({ path: f({ path: '/music/Song/Song.ardour' }), win: f({ path: 'C:\\Music\\Song\\Song.ardour' }), dir: f({ dir: '/a/b/' }), folder: f({ folder: '/a/c' }),
        engine: f({}, { engineSessionPath: '/music/Two/Two.ardour' }), state: f({}, { engineState: { session: '/music/Three/Three.ardour' } }),
        demo: f({ path: '/mock/demo.ardour' }), practice: f({}, { userMock: true, engineSessionPath: '/music/Two/Two.ardour' }), home: f({ dir: '~/Music/x' }), none: f({}) });
});
""")
        self.assertEqual(r, {"path": "/music/Song", "win": "C:\\Music\\Song", "dir": "/a/b", "folder": "/a/c", "engine": "/music/Two",
                             "state": "/music/Three", "demo": "", "practice": "", "home": "", "none": ""})

    def test_a_snapshot_without_a_path_opens_from_the_folder_of_a_song_that_was_opened_again(self):
        r = _pagejs.run(self, SETUP + r"""
P.load(['snapshots.js']);
run(async () => {
  HX.api = { inApp: true }; HX.toast = () => {}; HX.connectEngine = async () => {};
  HX.mcp.connected = true; HX.mcp.listSnapshots = async () => ({ snapshots: ['Take 2'] });
  const posted = []; HX.guardedPost = async (url, body) => { posted.push([url, body.path]); return { connected: true }; };
  const listed = (await HX.refreshSnapshots()).map((s) => s.file);
  delete HX.S.session.folder;
  await HX.switchSnapshot({ name: 'Take 2' });
  out({ listed, posted });
});
""")
        self.assertEqual(r["listed"], ["/music/Song/Take 2.ardour"])
        self.assertEqual(r["posted"], [["/api/daw/open", "/music/Song/Take 2.ardour"]])

    def test_no_script_reads_the_songs_folder_by_itself_where_a_reopened_song_has_none(self):
        for name in ("regions.js", "tempo_map_lane.js", "mixer.js"):
            js = (_pagejs.DAW_JS / name).read_text(encoding="utf-8")
            for bare in ("session_dir: S", "sessDir = S", "sess.exportDir || sess.dir"):
                self.assertFalse(bare in js, name + ": " + bare)
            self.assertIn("HX.songParts.folder()", js, name)

    def test_after_another_song_is_opened_its_path_is_known_before_anything_is_read(self):
        """The page kept the path of the song before it until the next look at the engine, so files could land in that song's folder."""
        app = (_pagejs.DAW_JS / "app.js").read_text(encoding="utf-8")
        a = app.index("  HX.guardedPost = async function")
        src = app[a:app.index("\n  };\n", a) + 6]
        r = _pagejs.run(self, SETUP + r"""
let dirtyAt = 0; const syncSave = () => {}; const performance = { now: () => 1 };
""" + src + r"""
run(async () => {
  HX.askUnsaved = async () => ({ discard: true });
  HX.engineSessionPath = '/music/Song/Song.ardour'; HX.engineState = { session: HX.engineSessionPath, pid: 1 }; HX.enginePid = 1;
  HX.api = { post: async () => ({ connected: true, session: '/music/New/New.ardour', pid: 2 }) };
  await HX.guardedPost('/api/daw/new', {}, 'x');
  const opened = [HX.engineSessionPath, HX.engineState.session, HX.enginePid];
  HX.api.post = async () => ({ connected: false, state: 'stopped' });
  await HX.guardedPost('/api/daw/stop', {}, 'x');
  out({ opened, after: HX.engineSessionPath });
});
""")
        self.assertEqual(r, {"opened": ["/music/New/New.ardour", "/music/New/New.ardour", 2], "after": "/music/New/New.ardour"})


class StarterTests(unittest.TestCase):
    BODY = SETUP + r"""
P.load(['templates.js']);
const made = []; const calls = [];
HX.api = { inApp: true, post: async (u, b) => { throw new Error('nothing is posted past the question about unsaved work: ' + u); } };
HX.toast = (m) => { HX.said = m; };
HX.startQuickNewProject = async (o) => { made.push(o); return HX.refuse ? false : true; };
HX.loadFromEngine = async () => { calls.push(['load']); };
HX.mcp.connected = true; const real = HX.mcp.call; HX.mcp.call = async (t, a) => { calls.push([t, a]); return t === 'tracks_add' ? { created: { routes: [{ id: 'r' + calls.length, name: a.name }] } } : {}; };
"""

    def test_a_starter_makes_a_song_beside_the_open_one_with_its_own_tracks(self):
        r = _pagejs.run(self, self.BODY + r"""
run(async () => {
  const ok = await HX.templates.applyTemplate({ id: 'waltz', name: 'Waltz', tempo: 96, timeSig: [3, 4], tracks: [{ name: 'Keys', kind: 'midi', color: '#aabbcc' }, { name: 'Voice', kind: 'audio' }] });
  out({ ok, made, calls, said: HX.said });
});
""")
        self.assertTrue(r["ok"])
        self.assertEqual(r["made"], [{"name": "Waltz Session", "folder": "/music", "silentToast": True}])   # no engine template of that name exists
        self.assertEqual([c[0] for c in r["calls"]], ["tempo_set_points", "tempo_set_meter", "tracks_add", "track_set_color", "tracks_add", "load"])
        self.assertEqual(r["calls"][0][1]["points"][0]["bpm"], 96)
        self.assertEqual((r["calls"][1][1]["divisions_per_bar"], r["calls"][1][1]["note_value"]), (3, 4))
        self.assertEqual([(c[1]["type"], c[1]["name"]) for c in r["calls"] if c[0] == "tracks_add"], [("midi", "Keys"), ("audio", "Voice")])

    def test_a_saved_template_is_the_engines_and_saying_no_leaves_the_song_alone(self):
        r = _pagejs.run(self, self.BODY + r"""
run(async () => {
  const ok = await HX.templates.applyTemplate({ id: 'mine', name: 'Mine', engineTemplate: true, engineName: 'Mine v2', tracks: [{ name: 'A' }] });
  const after = calls.length;
  HX.refuse = true; const no = await HX.templates.applyTemplate({ id: 'b', name: 'B', tracks: [{ name: 'A' }] });
  out({ ok, template: made[0].template, after, no, calls: calls.length, open: typeof HX.templates.open });
});
""")
        self.assertEqual(r, {"ok": True, "template": "Mine v2", "after": 0, "no": False, "calls": 0, "open": "function"})


if __name__ == "__main__":
    unittest.main()
