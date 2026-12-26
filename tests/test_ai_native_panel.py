"""The AI Arranger panel with the native engine: its download card, "Make a part", "Remix", and where their results land.
Runs the page script in node with the stand-in page of tests/test_ai_arranger_panel.py."""
import shutil
import unittest

from tests import test_ai_arranger_panel as P

MORE = r"""
const GB = 1e9;
const offer = (o) => Object.assign({ supported: true, why: null, ram_gb: 32, max_s: 600, set: null, program: true, program_help: null,
  sizes: [{ id: 'full', label: 'Full quality', bytes: 3.7 * GB, left: 3.7 * GB, recommended: true }, { id: 'small', label: 'Smaller files', bytes: 2.6 * GB, left: 2.6 * GB, recommended: false }],
  licences: [{ what: 'ACE-Step 1.5 (the music model)', licence: 'MIT', owner: 'ACE-Step', url: 'https://example.invalid/a' },
    { what: 'Qwen3-Embedding-0.6B', licence: 'Apache 2.0', owner: 'Alibaba Cloud', url: 'https://example.invalid/q' }], from: 'huggingface.co/x' }, o || {});
const native = (o, m) => Object.assign({ id: 'ace-step-native', name: 'ACE-Step 1.5 (native)', state: 'not_installed', installed: false, rss_mb: 0, offer: offer(o) }, m || {});
const python = (on) => ({ id: 'ace-step-1.5', name: 'ACE-Step 1.5', state: on ? 'stopped' : 'not_installed', installed: !!on, rss_mb: 0 });
const ready = () => ({ models: [native({ set: 'full' }, { state: 'stopped', installed: true }), python(false)], free_disk_gb: 80 });
const parts = () => { const m = ready(); Object.assign(m.models[0].offer, { parts: true, redo: true }); return m; };       /* the switches in ace_native.py */
const role = (n, r) => all(n).filter((e) => e.attrs && e.attrs['data-role'] === r);
const show = async (models, mode) => { apiState = { models: Array.isArray(models) ? { models, free_disk_gb: 80 } : models, jobs: apiState.jobs || [] };
  HX.openAiArranger(mode); await HX.aiArranger.refresh(); return document.body.children[0]; };
const type = (el, v) => el.listeners.input({ target: { value: v } });
const sent = () => posts.filter((p) => p.u === '/api/daw/ai/jobs').map((p) => p.b);
"""


@unittest.skipUnless(shutil.which("node"), "node is required for JS runtime checks")
class NativePanelTests(unittest.TestCase):
    def js(self, body):
        return P.AiArrangerPanelTests.run_node(self, MORE + body)

    def test_the_download_is_offered_first_with_size_and_licences(self):
        out = self.js(r"""
const p = await show([native(), python(false)]);
const text = p.textContent;
await click(byAct(p, 'size-small')[0]);
await click(byAct(p, 'install')[0]);
console.log(JSON.stringify({ text, n: byAct(p, 'install').length, py: byAct(p, 'install-python').length, posts, gen: byAct(p, 'generate').length }));
""")
        for w in ("Full quality · 3.7 GB", "Smaller files · 2.6 GB", "Download 3.7 GB", "80 GB free", "MIT, by ACE-Step", "Apache 2.0, by Alibaba Cloud"):
            self.assertIn(w, out["text"])
        self.assertLess(out["text"].index("Download the music model"), out["text"].index("The Python version"))
        self.assertEqual((out["n"], out["py"], out["gen"]), (1, 1, 0))
        self.assertEqual(out["posts"], [{"u": "/api/daw/ai/models/install", "b": {"model": "ace-step-native", "size": "small"}}])

    def test_progress_stop_and_continue(self):
        out = self.js(r"""
let p = await show([native({}, { state: 'installing', download: { done: 1.5 * GB, total: 3 * GB }, install_log_tail: ['File 2 of 3'] }), python(false)]);
const during = p.textContent;
await click(byAct(p, 'dl-cancel')[0]);
const o = offer(); o.sizes[0].left = 1.7 * GB;
apiState.models = { models: [native(o), python(false)], free_disk_gb: 80 }; await HX.aiArranger.refresh();
console.log(JSON.stringify({ during, after: p.textContent, posts }));
""")
        self.assertIn("1.5 GB of 3.0 GB · 50%", out["during"])
        self.assertIn("File 2 of 3", out["during"])
        self.assertIn("Continue (1.7 GB left)", out["after"])
        self.assertEqual(out["posts"], [{"u": "/api/daw/ai/models/cancel-install", "b": {"model": "ace-step-native"}}])

    def test_too_small_and_no_program_offer_no_download(self):
        out = self.js(r"""
let p = await show([native({ supported: false, why: 'This computer has 4 GB of memory.', sizes: [] })]);
const small = [p.textContent, byAct(p, 'install').length];
apiState.models = { models: [native({ program: false, program_help: 'Build it with one command' })] }; await HX.aiArranger.refresh();
console.log(JSON.stringify({ small, none: [p.textContent, byAct(p, 'install').length] }));
""")
        self.assertIn("4 GB of memory", out["small"][0])
        self.assertIn("one command", out["none"][0])
        self.assertEqual((out["small"][1], out["none"][1]), (0, 0))

    def test_remove_asks_first(self):
        out = self.js(r"""
let answer = false; HX.confirm = async () => answer;
const p = await show(ready());
await click(byAct(p, 'model-remove')[0]); const first = posts.length;
answer = true; await click(byAct(p, 'model-remove')[0]);
console.log(JSON.stringify({ first, posts }));
""")
        self.assertEqual(out["first"], 0)
        self.assertEqual(out["posts"], [{"u": "/api/daw/ai/models/remove", "b": {"model": "ace-step-native"}}])

    def test_with_the_python_engine_only_the_new_jobs_ask_for_the_download(self):
        out = self.js(r"""
const p = await show([native(), python(true)]);
const add = [byAct(p, 'generate').length, role(p, 'native-card').length];
await click(byAct(p, 'tab-remix')[0]);
const remix = [byAct(p, 'generate').length, role(p, 'native-card').length, role(p, 'needs-native').length];
console.log(JSON.stringify({ add, remix, make: byAct(p, 'tab-make').length, no: role(p, 'no-parts').length }));
""")
        self.assertEqual(out["add"], [1, 0])
        self.assertEqual(out["remix"], [0, 1, 1])
        self.assertEqual((out["make"], out["no"]), (0, 0))

    def test_no_new_parts_on_this_computer(self):
        out = self.js(r"""
const tabs = (p) => all(p).map((e) => (e.attrs || {})['data-act'] || '').filter((a) => /^tab-/.test(a));
const p = await show(ready());
const here = { tabs: tabs(p), mode: HX.aiArranger.state.mode, text: p.textContent };
await show(ready(), 'make');
const asked = HX.aiArranger.state.mode;
await click(byAct(p, 'engine-lyria')[0]);
const lyria = { tabs: tabs(p), no: role(p, 'no-parts').length };
await click(byAct(p, 'tab-add')[0]);
await click(byAct(p, 'engine-ace')[0]);
console.log(JSON.stringify({ here, asked, lyria, back: HX.aiArranger.state.mode, on: tabs(await show(parts())) }));
""")
        self.assertEqual(out["here"]["tabs"], ["tab-remix"])
        self.assertEqual((out["here"]["mode"], out["asked"], out["back"]), ("remix", "remix", "remix"))
        self.assertNotIn("Make a part", out["here"]["text"])
        self.assertIn("For a new instrument part, or to redo a section, choose Google Lyria 4", out["here"]["text"])
        self.assertEqual((out["lyria"]["tabs"], out["lyria"]["no"]), (["tab-add", "tab-redo"], 0))
        self.assertEqual(out["on"], ["tab-add", "tab-make", "tab-redo", "tab-remix"])

    def test_make_a_part_in_the_loop_or_so_many_bars_at_the_playhead(self):
        out = self.js(r"""
const p = await show(parts(), 'make');
const every = all(p).filter((e) => /^part-/.test((e.attrs || {})['data-act'] || '')).length;
await click(byAct(p, 'generate')[0]);
const none = [sent().length, p.textContent];
type(role(p, 'desc')[0], 'warm upright bass');
await click(byAct(p, 'count-1')[0]);
await click(byAct(p, 'generate')[0]);
HX.S.session.loop.on = false; HX.S.transport = { beat: 33.2 }; HX.S.session.sig = [3, 4];
await click(byAct(p, 'bars-4')[0]);
const line = role(p, 'region')[0].textContent;
await click(byAct(p, 'generate')[0]);
console.log(JSON.stringify({ parts: every, none, sent: sent(), line }));
""")
        self.assertEqual(out["parts"], 10)                      # every instrument, no singing
        self.assertEqual(out["none"][0], 0)
        self.assertIn("Describe the part", out["none"][1])
        a, b = out["sent"]
        self.assertEqual(a["kind"], "make_part")
        q = a["params"]
        self.assertEqual((q["part"], q["caption"], q["count"], q["start_s"], q["end_s"], q["bpm"], q["timesignature"]),
                         ("bass", "warm upright bass", 1, 4.0, 8.0, 120, "4"))
        self.assertEqual(len(q["sources"]), 2)
        self.assertEqual([x["track_db"] for x in q["sources"]], [0, 0])
        # the seconds of the song's own beats, from its tempo map, in and around the range
        self.assertEqual((q["bar_beats"], q["beats"]["first"], q["beats"]["times"][:3]), (4, 0, [0, 0.5, 1]))
        self.assertGreaterEqual(q["beats"]["times"][-1], 8.0 + 24)
        # 3/4: the playhead at beat 33.2 is nearest to bar 12 (beat 33); four bars are 12 beats, 6 s at 120
        q = b["params"]
        self.assertEqual((q["start_s"], q["end_s"], q["timesignature"], q["bars"]), (16.5, 22.5, "3", 4))
        self.assertEqual(q["bar_beats"], 3)
        self.assertIn("Starts at bar 12 (the playhead), 4 bars, 6.0 s", out["line"])

    def test_remix_the_selected_clip(self):
        out = self.js(r"""
HX.S.session.tracks[1].clips[0].start = 8; HX.S.session.tracks[1].clips[0].len = 16;
HX.selectedClipIds = () => ['c2'];
const p = await show(ready(), 'remix');
type(role(p, 'desc')[0], 'dub reggae');
const steps = ['close', 'free', 'freest', 'closest'].map((x) => byAct(p, 'strength-' + x).length);
const help = role(p, 'strength-help')[0].textContent;
await click(byAct(p, 'strength-free')[0]);
await click(byAct(p, 'generate')[0]);
await click(byAct(p, 'from-mix')[0]);
await click(byAct(p, 'generate')[0]);
console.log(JSON.stringify({ sent: sent(), text: p.textContent, steps, help }));
""")
        self.assertEqual(out["steps"], [1, 1, 1, 0])
        self.assertIn("The same notes", out["help"])                      # close is what you get without choosing
        clip, mix = (x["params"] for x in out["sent"])
        self.assertEqual([x["kind"] for x in out["sent"]], ["remix_clip"] * 2)
        self.assertEqual((clip["strength"], clip["start_s"], clip["end_s"], clip["src_track_id"], clip["track_name"]),
                         ("free", 4.0, 12.0, "T2", "p"))
        self.assertEqual([s["path"] for s in clip["sources"]], ["/songs/Song/p.wav"])
        self.assertEqual((mix["start_s"], mix["end_s"], len(mix["sources"]), mix["src_track_id"]), (4.0, 8.0, 2, None))

    def test_a_remix_lands_on_a_new_track_below_its_source_and_mutes_nothing(self):
        out = self.js(r"""
const job = { id: 'r1', kind: 'remix_clip', state: 'done', created_at: 1, params: { src_track_id: 'T1', track_name: 'd', start_s: 4, end_s: 8, count: 1, caption: 'dub', session_dir: '/songs/Song' },
  result: { variants: [{ path: '/songs/Song/AI Parts/r.wav', name: 'd (remix 1)', color: '#c77dd8', position_s: 4 }], dropped: [] } };
apiState = { jobs: [job] };
const p = await show(ready());
await HX.aiArranger.landJob(job);
console.log(JSON.stringify({ names: HX.S.session.tracks.map((t) => t.name), commits, at: calls.filter((c) => c.tool === 'session_import_audio').map((c) => c.args.position_samples),
  split: calls.filter((c) => c.tool === 'region_split').length, text: p.textContent }));
""")
        self.assertEqual(sorted(out["names"]), ["Drums", "Piano", "d (remix 1)"])
        self.assertEqual(out["at"], [192000])
        self.assertEqual(out["split"], 0)
        self.assertEqual([c["params"] for c in out["commits"]], [["aiArrangerTracks"]])
        self.assertIn("Remix: d", out["text"])

    def test_too_long_for_this_computer(self):
        out = self.js(r"""
const m = parts(); m.models[0].offer.max_s = 3;
const p = await show(m, 'make');
type(role(p, 'desc')[0], 'x');
await click(byAct(p, 'generate')[0]);
console.log(JSON.stringify({ n: sent().length, text: p.textContent }));
""")
        self.assertEqual(out["n"], 0)
        self.assertIn("the limit is 0:03", out["text"])

    def test_lyria_has_no_make_or_remix_tab(self):
        out = self.js(r"""
const p = await show(ready(), 'remix');
await click(byAct(p, 'engine-lyria')[0]);
const mode = HX.aiArranger.state.mode, tabs = byAct(p, 'tab-make').length;
HX.openAiArranger('remix');
console.log(JSON.stringify({ mode, tabs, engine: HX.aiArranger.state.engine }));
""")
        self.assertEqual((out["mode"], out["tabs"], out["engine"]), ("add", 0, "ace-step"))


if __name__ == "__main__":
    unittest.main()
