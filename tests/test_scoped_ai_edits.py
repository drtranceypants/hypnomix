"""Tests for Bar-Marked Scoped AI Edits (backend + frontend JS contract & shortcuts)."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from hypnomix.app import daw_scoped_edits as DSE
from tests import _timeouts

REPO_ROOT = Path(__file__).resolve().parents[1]
ASK_AI_JS = REPO_ROOT / "hypnomix" / "app" / "daw" / "js" / "ask_ai_selection.js"
ASK_AI_CSS = REPO_ROOT / "hypnomix" / "app" / "daw" / "css" / "ask_ai_selection.css"

needs_node = unittest.skipUnless(shutil.which("node"), "node is not installed")


def _sample_session() -> dict:
    """Two-track 4/4 session spanning 8 bars (32 beats)."""
    return {
        "tempo": 120,
        "key": "A",
        "scale": "Minor",
        "meter": [4, 4],
        "tracks": [
            {
                "id": "t_bass",
                "name": "Bass",
                "faderDb": -3.0,
                "pan": 0.0,
                "mute": False,
                "clips": [
                    {
                        "id": "c_bass_intro",
                        "name": "Bass Intro",
                        "start": 0.0,
                        "len": 16.0,
                        "notes": [
                            {"id": "n1", "t": 0.0, "len": 1.0, "pitch": 45, "vel": 96},
                            {"id": "n2", "t": 4.0, "len": 1.0, "pitch": 48, "vel": 94},
                            {"id": "n3", "t": 8.0, "len": 1.0, "pitch": 50, "vel": 92},
                            {"id": "n4", "t": 12.0, "len": 1.0, "pitch": 52, "vel": 95},
                        ],
                    },
                    {
                        "id": "c_bass_chorus",
                        "name": "Bass Chorus",
                        "start": 16.0,
                        "len": 16.0,
                        "notes": [
                            {"id": "n5", "t": 0.0, "len": 1.0, "pitch": 45, "vel": 100},
                            {"id": "n6", "t": 4.0, "len": 1.0, "pitch": 43, "vel": 98},
                        ],
                    },
                ],
                "automation": {
                    "filter_cutoff": [
                        {"beat": 2.0, "value": 0.5},
                        {"beat": 8.0, "value": 0.6},
                    ]
                },
            },
            {
                "id": "t_vocal",
                "name": "Lead Vocal",
                "faderDb": 0.0,
                "pan": 0.0,
                "mute": False,
                "clips": [
                    {
                        "id": "c_vox_1",
                        "name": "Vocal Verse",
                        "start": 0.0,
                        "len": 16.0,
                        "gainDb": 0.0,
                    }
                ],
            },
        ],
    }


def _run_node_stdin(script: str) -> dict:
    proc = subprocess.run(
        ["node", "-"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=_timeouts.scaled(20),
    )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1])


class NormalizeScopeTest(unittest.TestCase):
    def test_defaults_to_moment(self):
        norm = DSE.normalize_scope(None)
        self.assertEqual(norm["mode"], "moment")
        self.assertEqual(norm["start_bar"], 1)
        self.assertEqual(norm["end_bar"], 1)
        self.assertEqual(norm["start_beat"], 0.0)
        self.assertEqual(norm["end_beat"], 4.0)
        self.assertFalse(norm["explicit_opt_in"])

    def test_moment_normalizes_tracks_and_bar_bounds(self):
        norm = DSE.normalize_scope({
            "mode": "moment",
            "track_ids": ["t_bass", "t_bass"],
            "track_names": ["Bass"],
            "start_bar": 3,
            "end_bar": 4,
            "beats_per_bar": 4,
        })
        self.assertEqual(norm["mode"], "moment")
        self.assertEqual(norm["track_ids"], ["t_bass"])
        self.assertEqual(norm["start_beat"], 8.0)
        self.assertEqual(norm["end_beat"], 16.0)
        self.assertIn("Bars 3-4", norm["label"])

    def test_song_requires_explicit_opt_in(self):
        with self.assertRaises(ValueError):
            DSE.normalize_scope({"mode": "song"})
        with self.assertRaises(ValueError):
            DSE.normalize_scope({"mode": "song", "explicit_opt_in": False})
        norm = DSE.normalize_scope({"mode": "song", "explicit_opt_in": True})
        self.assertEqual(norm["mode"], "song")
        self.assertTrue(norm["explicit_opt_in"])

    def test_rejects_unknown_scope_or_inverted_bars(self):
        with self.assertRaises(ValueError):
            DSE.normalize_scope({"mode": "universe"})
        with self.assertRaises(ValueError):
            DSE.normalize_scope({"mode": "moment", "start_bar": 5, "end_bar": 3})
        with self.assertRaises(ValueError):
            DSE.normalize_scope({"mode": "moment", "start_bar": 0, "end_bar": 2})


class ScopeReachCheckTest(unittest.TestCase):
    def test_clean_moment_edit_passes(self):
        before = _sample_session()
        after = copy.deepcopy(before)
        # Edit only Bar 3 (beats 8..12) on Bass
        after["tracks"][0]["clips"][0]["notes"][2]["pitch"] = 53
        after["tracks"][0]["clips"][0]["notes"].append(
            {"id": "n_new", "t": 10.0, "len": 0.5, "pitch": 55, "vel": 90}
        )
        # Ignore ephemeral meter updates
        after["tracks"][1]["meter"] = {"l": -12.0, "r": -11.5, "pk": -9.0}

        res = DSE.check_scope_reach(before, after, {
            "mode": "moment",
            "track_ids": ["t_bass"],
            "track_names": ["Bass"],
            "start_bar": 3,
            "end_bar": 3,
        })
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["violations"], [])
        self.assertIn("Scope clean", res["summary"])

    def test_moment_allows_mono_note_release_tail_tolerance(self):
        before = _sample_session()
        after = copy.deepcopy(before)
        # Bar 3 ends at beat 12.0; note starts at beat 11.5 and releases at 12.35 (within 0.5 beat tolerance)
        after["tracks"][0]["clips"][0]["notes"].append(
            {"id": "n_tail_ok", "t": 11.5, "len": 0.85, "pitch": 52, "vel": 88}
        )
        ok_res = DSE.check_scope_reach(before, after, {
            "mode": "moment",
            "track_ids": ["t_bass"],
            "start_bar": 3,
            "end_bar": 3,
            "tail_tolerance_beats": 0.5,
        })
        self.assertTrue(ok_res["ok"], ok_res)

        # Excessive ring-out to beat 14.0 (2 beats past boundary) must fail
        after_spill = copy.deepcopy(before)
        after_spill["tracks"][0]["clips"][0]["notes"].append(
            {"id": "n_tail_bad", "t": 11.5, "len": 2.5, "pitch": 52, "vel": 88}
        )
        bad_res = DSE.check_scope_reach(before, after_spill, {
            "mode": "moment",
            "track_ids": ["t_bass"],
            "start_bar": 3,
            "end_bar": 3,
            "tail_tolerance_beats": 0.5,
        })
        self.assertFalse(bad_res["ok"])
        self.assertEqual(bad_res["violations"][0]["kind"], "midi_out_of_range")

    def test_moment_out_of_range_bar_edit_fails(self):
        before = _sample_session()
        after = copy.deepcopy(before)
        # Bar 1 note (beat 0.0) altered while only Bar 3 is marked
        after["tracks"][0]["clips"][0]["notes"][0]["pitch"] = 40
        res = DSE.check_scope_reach(before, after, {
            "mode": "moment",
            "track_ids": ["t_bass"],
            "start_bar": 3,
            "end_bar": 3,
        })
        self.assertFalse(res["ok"])
        self.assertEqual(res["violations"][0]["kind"], "midi_out_of_range")
        self.assertEqual(res["violations"][0]["bar"], 1)

    def test_moment_out_of_range_clip_and_automation_fail(self):
        before = _sample_session()
        after = copy.deepcopy(before)
        # Modify chorus clip at Bar 5 (beats 16..32) + automation at Bar 1 (beat 2.0)
        after["tracks"][0]["clips"][1]["gainDb"] = -4.0
        after["tracks"][0]["automation"]["filter_cutoff"][0]["value"] = 0.9
        res = DSE.check_scope_reach(before, after, {
            "mode": "moment",
            "track_ids": ["t_bass"],
            "start_bar": 3,
            "end_bar": 3,
        })
        self.assertFalse(res["ok"])
        kinds = {v["kind"] for v in res["violations"]}
        self.assertIn("clip_out_of_range", kinds)
        self.assertIn("automation_out_of_range", kinds)

    def test_moment_wrong_track_edit_fails(self):
        before = _sample_session()
        after = copy.deepcopy(before)
        after["tracks"][1]["clips"][0]["gainDb"] = 2.5
        res = DSE.check_scope_reach(before, after, {
            "mode": "moment",
            "track_ids": ["t_bass"],
            "start_bar": 3,
            "end_bar": 4,
        })
        self.assertFalse(res["ok"])
        self.assertEqual(res["violations"][0]["kind"], "track_out_of_scope")
        self.assertEqual(res["violations"][0]["track_id"], "t_vocal")

    def test_track_scope_allows_full_track_and_blocks_other_tracks(self):
        before = _sample_session()
        after_ok = copy.deepcopy(before)
        after_ok["tracks"][0]["faderDb"] = -1.5
        after_ok["tracks"][0]["clips"][1]["notes"][0]["pitch"] = 47
        res_ok = DSE.check_scope_reach(before, after_ok, {
            "mode": "track",
            "track_ids": ["t_bass"],
            "track_names": ["Bass"],
        })
        self.assertTrue(res_ok["ok"], res_ok)

        after_bad = copy.deepcopy(after_ok)
        after_bad["tracks"][1]["faderDb"] = -6.0
        res_bad = DSE.check_scope_reach(before, after_bad, {
            "mode": "track",
            "track_ids": ["t_bass"],
        })
        self.assertFalse(res_bad["ok"])
        self.assertEqual(res_bad["violations"][0]["kind"], "track_out_of_scope")

    def test_song_scope_allows_whole_song(self):
        before = _sample_session()
        after = copy.deepcopy(before)
        after["tempo"] = 126
        after["tracks"][0]["faderDb"] = -5.0
        after["tracks"][1]["clips"][0]["gainDb"] = -2.0
        res = DSE.check_scope_reach(before, after, {
            "mode": "song",
            "explicit_opt_in": True,
        })
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["violations"], [])


class ScopedEditStoreAndRoutesTest(unittest.TestCase):
    def setUp(self):
        DSE.reset_stores()

    def tearDown(self):
        DSE.reset_stores()

    def test_full_lifecycle_begin_verify_try3_duplicates_toggle_ab_and_reject(self):
        with tempfile.TemporaryDirectory() as td:
            before = _sample_session()
            scope = {
                "mode": "moment",
                "track_ids": ["t_bass"],
                "track_names": ["Bass"],
                "start_bar": 3,
                "end_bar": 3,
            }

            code, began = DSE.handle_post("/api/daw/scoped-edit/begin", {
                "session_dir": td,
                "scope": scope,
                "before_state": before,
                "prompt": "Make Bar 3 bass syncopated",
                "try_three": True,
            })
            self.assertEqual(code, 200)
            self.assertTrue(began["ok"])
            mark_id = began["mark_id"]
            self.assertEqual(began["ab_mode"], "before")

            # Unchanged candidate rejected
            code_same, res_same = DSE.handle_post("/api/daw/scoped-edit/verify", {
                "session_dir": td,
                "mark_id": mark_id,
                "after_state": copy.deepcopy(before),
            })
            self.assertEqual(code_same, 409)
            self.assertFalse(res_same["ok"])
            self.assertTrue(res_same["duplicate"])
            self.assertEqual(res_same["reason"], "unchanged")

            # Variant 1 (clean)
            v1 = copy.deepcopy(before)
            v1["tracks"][0]["clips"][0]["notes"][2]["pitch"] = 53
            code1, res1 = DSE.handle_post("/api/daw/scoped-edit/verify", {
                "session_dir": td,
                "mark_id": mark_id,
                "after_state": v1,
                "label": "Syncopated A",
                "summary": "Syncopated octave jump in Bar 3",
            })
            self.assertEqual(code1, 200)
            self.assertEqual(res1["slot"], 1)
            self.assertTrue(res1["reach_check"]["ok"])

            # Duplicate of Variant 1 rejected
            code_dup, res_dup = DSE.handle_post("/api/daw/scoped-edit/verify", {
                "session_dir": td,
                "mark_id": mark_id,
                "after_state": copy.deepcopy(v1),
            })
            self.assertEqual(code_dup, 409)
            self.assertTrue(res_dup["duplicate"])
            self.assertEqual(res_dup["reason"], "duplicate_variant")
            self.assertEqual(res_dup["existing_slot"], 1)

            # Variant 2 (clean) & Variant 3 (out-of-scope violation flagged but recorded for review)
            v2 = copy.deepcopy(before)
            v2["tracks"][0]["clips"][0]["notes"][2]["pitch"] = 55
            code2, res2 = DSE.handle_post("/api/daw/scoped-edit/verify", {
                "session_dir": td,
                "after_state": v2,
                "label": "Groove B",
            })
            self.assertEqual(code2, 200)
            self.assertEqual(res2["slot"], 2)

            v3 = copy.deepcopy(before)
            v3["tracks"][0]["clips"][0]["notes"][2]["pitch"] = 57
            v3["tracks"][1]["faderDb"] = -9.0  # leaked onto vocal track!
            code3, res3 = DSE.handle_post("/api/daw/scoped-edit/verify", {
                "session_dir": td,
                "after_state": v3,
                "label": "Wild C",
            })
            self.assertEqual(code3, 200)
            self.assertEqual(res3["slot"], 3)
            self.assertFalse(res3["reach_check"]["ok"])

            # 4th candidate without explicit slot rejected as full
            v4 = copy.deepcopy(before)
            v4["tracks"][0]["clips"][0]["notes"][2]["pitch"] = 58
            code4, res4 = DSE.handle_post("/api/daw/scoped-edit/verify", {
                "session_dir": td,
                "after_state": v4,
            })
            self.assertEqual(code4, 409)
            self.assertEqual(res4["reason"], "variants_full")

            # Toggle A/B: after -> before -> after -> switch to slot 1
            code_b, res_b = DSE.handle_post("/api/daw/scoped-edit/toggle-ab", {"session_dir": td})
            self.assertEqual(code_b, 200)
            self.assertEqual(res_b["ab_mode"], "before")
            self.assertEqual(res_b["state"]["tracks"][0]["clips"][0]["notes"][2]["pitch"], 50)

            code_a, res_a = DSE.handle_post("/api/daw/scoped-edit/toggle-ab", {"session_dir": td})
            self.assertEqual(code_a, 200)
            self.assertEqual(res_a["ab_mode"], "after")
            self.assertEqual(res_a["active_variant"], 3)

            code_s1, res_s1 = DSE.handle_post("/api/daw/scoped-edit/toggle-ab", {
                "session_dir": td,
                "variant_slot": 1,
            })
            self.assertEqual(code_s1, 200)
            self.assertEqual(res_s1["active_variant"], 1)
            self.assertTrue(res_s1["reach_check"]["ok"])
            self.assertEqual(res_s1["state"]["tracks"][0]["clips"][0]["notes"][2]["pitch"], 53)

            # GET status reflects active mark, variants, and reach_check
            code_st, st = DSE.handle_get("/api/daw/scoped-edit/status", {"session_dir": td})
            self.assertEqual(code_st, 200)
            self.assertTrue(st["active"])
            self.assertEqual(len(st["variants"]), 3)
            self.assertEqual(st["active_variant"], 1)

            # Reject (X-key Take Back): restores Before & logs into undone
            code_rej, rej = DSE.handle_post("/api/daw/scoped-edit/reject", {
                "session_dir": td,
                "reason": "too busy in bar 3",
            })
            self.assertEqual(code_rej, 200)
            self.assertTrue(rej["restored"])
            self.assertEqual(rej["state"]["tracks"][0]["clips"][0]["notes"][2]["pitch"], 50)
            self.assertEqual(len(rej["undone"]), 1)
            self.assertEqual(rej["undone"][0]["summary"], "Syncopated octave jump in Bar 3")
            self.assertEqual(rej["undone"][0]["reason"], "too busy in bar 3")

            # Reload from disk in a fresh store to prove atomic persistence
            DSE.reset_stores()
            engine = SimpleNamespace(session=td)
            code_st2, st2 = DSE.handle_get("/api/daw/scoped-edit/status", engine=engine)
            self.assertEqual(code_st2, 200)
            self.assertFalse(st2["active"])
            self.assertEqual(len(st2["undone"]), 1)
            self.assertEqual(st2["undone"][0]["mark_id"], mark_id)

            # Unrelated routes return None; unknown scoped-edit route returns 404
            self.assertIsNone(DSE.handle_get("/api/daw/state"))
            self.assertIsNone(DSE.handle_post("/api/daw/save", {}))
            self.assertEqual(DSE.handle_get("/api/daw/scoped-edit/nope")[0], 404)
            self.assertEqual(DSE.handle_post("/api/daw/scoped-edit/nope", {})[0], 404)

    def test_path_confinement_rejects_traversal_and_symlinks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "workspace"
            sess = root / "song_a"
            outside = Path(td) / "outside"
            sess.mkdir(parents=True)
            outside.mkdir(parents=True)

            # Explicit '..' traversal rejected
            with self.assertRaises(ValueError):
                DSE.ScopedEditStore(str(sess / ".." / "outside"))

            # Null byte rejected
            with self.assertRaises(ValueError):
                DSE.ScopedEditStore(str(sess) + "\x00bad")

            # Escaping allowed_root rejected
            with self.assertRaises(ValueError):
                DSE.ScopedEditStore(outside, allowed_root=root)

            # Symlinked .hypnomix scratch dir rejected
            symlink_dir = sess / ".hypnomix"
            os.symlink(str(outside), str(symlink_dir))
            try:
                with self.assertRaises(ValueError):
                    DSE.ScopedEditStore(sess)
            finally:
                symlink_dir.unlink()

            # Symlinked scratch file rejected
            real_dir = sess / ".hypnomix"
            real_dir.mkdir()
            secret_target = outside / "escape.json"
            secret_target.write_text("{}", encoding="utf-8")
            os.symlink(str(secret_target), str(real_dir / "scoped_edits.json"))
            try:
                with self.assertRaises(ValueError):
                    DSE.ScopedEditStore(sess)
            finally:
                (real_dir / "scoped_edits.json").unlink()


class FrontendScopedAiEditsJsTest(unittest.TestCase):
    @needs_node
    def test_ask_ai_selection_js_has_zero_syntax_errors(self):
        proc = subprocess.run(
            ["node", "--check", str(ASK_AI_JS)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_timeouts.scaled(15),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    @needs_node
    def test_scope_pills_contract_formatting_try3_review_bar_and_bx_shortcuts(self):
        # Piped via stdin to ["node", "-"] (never `node -e`)
        harness = f"""
const fs = require('fs');

class ClassList {{
  constructor() {{ this._s = new Set(); }}
  add(...xs) {{ xs.forEach((x) => this._s.add(x)); }}
  remove(...xs) {{ xs.forEach((x) => this._s.delete(x)); }}
  toggle(x, f) {{
    if (f === undefined) {{ if (this._s.has(x)) {{ this._s.delete(x); return false; }} this._s.add(x); return true; }}
    if (f) this._s.add(x); else this._s.delete(x);
    return !!f;
  }}
  contains(x) {{ return this._s.has(x); }}
}}

class El {{
  constructor(tag) {{
    this.tagName = String(tag || 'div').toUpperCase();
    this.id = '';
    this.classList = new ClassList();
    this.attrs = Object.create(null);
    this.style = Object.create(null);
    this.children = [];
    this.parentElement = null;
    this.parentNode = null;
    this.listeners = Object.create(null);
    this.value = '';
    this.disabled = false;
    this.checked = false;
    this.isConnected = false;
    this._text = '';
  }}
  setAttribute(k, v) {{
    this.attrs[k] = String(v);
    if (k === 'id') this.id = String(v);
    if (k === 'disabled') this.disabled = true;
  }}
  getAttribute(k) {{
    return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null;
  }}
  addEventListener(ev, fn) {{
    (this.listeners[ev] = this.listeners[ev] || []).push(fn);
  }}
  dispatch(ev, payload) {{
    const e = Object.assign({{
      target: this,
      defaultPrevented: false,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{}},
      stopImmediatePropagation() {{}},
    }}, payload || {{}});
    (this.listeners[ev] || []).slice().forEach((fn) => fn(e));
    return e;
  }}
  click() {{
    if (this.disabled) return;
    this.dispatch('click', {{}});
  }}
  focus() {{ document.activeElement = this; }}
  append(...nodes) {{
    nodes.forEach((n) => {{
      if (n == null || n === false) return;
      if (typeof n === 'string' || typeof n === 'number') {{
        const tn = new El('#TEXT');
        tn._text = String(n);
        tn.parentElement = this;
        tn.parentNode = this;
        this.children.push(tn);
      }} else {{
        n.parentElement = this;
        n.parentNode = this;
        n.isConnected = true;
        this.children.push(n);
      }}
    }});
  }}
  remove() {{
    if (this.parentNode) {{
      const i = this.parentNode.children.indexOf(this);
      if (i >= 0) this.parentNode.children.splice(i, 1);
    }}
    this.parentNode = null;
    this.parentElement = null;
    this.isConnected = false;
  }}
  get textContent() {{
    if (this.tagName === '#TEXT') return this._text;
    return this.children.map((c) => c.textContent).join('');
  }}
  set textContent(v) {{
    this.children = [];
    this._text = String(v == null ? '' : v);
    if (this.tagName !== '#TEXT') {{
      const tn = new El('#TEXT');
      tn._text = this._text;
      this.children.push(tn);
    }}
  }}
  all() {{
    const out = [this];
    this.children.forEach((c) => {{ out.push(...c.all()); }});
    return out;
  }}
  querySelectorAll(sel) {{
    const all = this.all();
    return all.filter((el) => {{
      if (sel.startsWith('#')) return el.id === sel.slice(1);
      if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
      return el.tagName.toLowerCase() === sel.toLowerCase();
    }});
  }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
}}

const body = new El('body');
body.isConnected = true;
const docListeners = Object.create(null);
global.window = global;
global.requestAnimationFrame = (fn) => fn();
global.document = {{
  body,
  readyState: 'complete',
  activeElement: body,
  createElement: (tag) => new El(tag),
  createTextNode: (t) => {{ const e = new El('#TEXT'); e._text = String(t); return e; }},
  addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
  dispatchDocKey(key, target, extra) {{
    const e = Object.assign({{
      key,
      target: target || body,
      defaultPrevented: false,
      metaKey: false,
      ctrlKey: false,
      altKey: false,
      isComposing: false,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopImmediatePropagation() {{}},
    }}, extra || {{}});
    (docListeners.keydown || []).slice().forEach((fn) => fn(e));
    return e;
  }},
  querySelector: (sel) => body.querySelector(sel),
  getElementById: (id) => body.all().find((el) => el.id === id) || null,
}};

const fetchCalls = [];
let fetchResponder = async (url, opts) => ({{
  ok: true,
  status: 200,
  json: async () => ({{ ok: true }}),
}});
global.fetch = async (url, opts) => {{
  const parsedBody = opts && opts.body ? JSON.parse(opts.body) : null;
  fetchCalls.push({{ url, method: (opts && opts.method) || 'GET', body: parsedBody }});
  return fetchResponder(url, opts, parsedBody);
}};

const askedPrompts = [];
const toasts = [];
global.HX = {{
  S: {{
    session: {{
      tempo: 118,
      key: 'A',
      scale: 'Minor',
      meter: [4, 4],
      tracks: [
        {{ id: 't1', name: 'Bass', clips: [{{ id: 'c1', start: 16, len: 16, notes: [{{ t: 0, len: 1, pitch: 45, vel: 90 }}] }}] }},
      ],
    }},
    history: [],
    future: [],
  }},
  assistantAsk: (prompt) => {{ askedPrompts.push(prompt); return true; }},
  toast: (msg) => {{ toasts.push(msg); }},
}};

const src = fs.readFileSync({json.dumps(str(ASK_AI_JS))}, 'utf8');
eval(src);

(async () => {{
  const out = {{}};

  // 1. Open modal on section selection -> defaults to 'moment'
  HX.askAIForSelection({{
    kind: 'section',
    startBeat: 16,
    endBeat: 32,
    track: {{ id: 't1', name: 'Bass' }},
    sectionName: 'Chorus',
  }});
  const pills = body.querySelectorAll('.hx-aai-scope-pill');
  out.pillCount = pills.length;
  out.pillScopes = pills.map((p) => p.getAttribute('data-scope'));
  out.defaultChecked = pills.map((p) => p.getAttribute('aria-checked'));

  // 2. Toggle Try 3 Variations and submit -> prompt embeds [SCOPE: ... | TRY: 3 variations | UNDONE: none]
  const try3Btn = document.getElementById('hxAskAiTry3');
  const input = document.getElementById('hxAskAiInput');
  const sendBtn = document.getElementById('hxAskAiSend');
  try3Btn.click();
  out.try3Pressed = try3Btn.getAttribute('aria-pressed');
  out.sendLabelTry3 = sendBtn.textContent;
  input.value = 'Add syncopated octave bounce';

  fetchResponder = async (url, _opts, bodyObj) => {{
    if (url.endsWith('/begin')) {{
      return {{ ok: true, status: 200, json: async () => ({{ ok: true, mark_id: 'm_1', scope: bodyObj.scope, ab_mode: 'before', variants: [], undone: [] }}) }};
    }}
    if (url.endsWith('/verify')) {{
      return {{
        ok: true,
        status: 200,
        json: async () => ({{
          ok: true,
          mark_id: 'm_1',
          slot: bodyObj.variant_slot || 1,
          ab_mode: 'after',
          active_variant: bodyObj.variant_slot || 1,
          variants: [{{ slot: 1, label: 'Take 1', reach_check: {{ ok: true, violations: [] }} }}],
          reach_check: {{ ok: true, violations: [], summary: 'Scope clean' }},
        }}),
      }};
    }}
    if (url.endsWith('/toggle-ab')) {{
      return {{
        ok: true,
        status: 200,
        json: async () => ({{
          ok: true,
          mark_id: 'm_1',
          ab_mode: 'before',
          active_variant: 1,
          state: {{ tempo: 118, tracks: [{{ id: 't1', name: 'Bass', clips: [{{ id: 'c1', start: 16, len: 16, notes: [{{ t: 0, len: 1, pitch: 45, vel: 90 }}] }}] }}] }},
          reach_check: {{ ok: true, violations: [] }},
          variants: [{{ slot: 1, label: 'Take 1', reach_check: {{ ok: true, violations: [] }} }}],
        }}),
      }};
    }}
    if (url.endsWith('/reject')) {{
      return {{
        ok: true,
        status: 200,
        json: async () => ({{
          ok: true,
          restored: true,
          mark_id: 'm_1',
          state: {{ tempo: 118, tracks: [{{ id: 't1', name: 'Bass', clips: [] }}] }},
          undone: [{{ mark_id: 'm_1', summary: 'Add syncopated octave bounce', reason: 'rejected by producer' }}],
        }}),
      }};
    }}
    return {{ ok: true, status: 200, json: async () => ({{ ok: true }}) }};
  }};

  sendBtn.click();
  await new Promise((r) => setTimeout(r, 10));
  out.firstPrompt = askedPrompts[0];

  // 3. Verify a candidate -> Mark Review Bar shows 'Scope clean' and variant chips
  const afterSnap = HX.scopedEdits.captureSessionSnapshot();
  afterSnap.tracks[0].clips[0].notes[0].pitch = 57;
  await HX.scopedEdits.verify(afterSnap, {{ variant_slot: 1, label: 'Take 1' }});
  const reachBadge = document.getElementById('hxScopedReachBadge');
  const abBtn = document.getElementById('hxScopedAbBtn');
  const var1 = document.getElementById('hxScopedVar1');
  const var2 = document.getElementById('hxScopedVar2');
  out.reachBadgeText = reachBadge ? reachBadge.textContent : '';
  out.reachBadgeClean = !!(reachBadge && reachBadge.classList.contains('is-clean'));
  out.abLabelAfter = abBtn ? abBtn.textContent : '';
  out.var1Disabled = var1 ? var1.disabled : null;
  out.var2Disabled = var2 ? var2.disabled : null;

  // 4. B and X shortcuts MUST be ignored when inside <input>, <textarea>, <select>, or contenteditable
  const callsBeforeInput = fetchCalls.length;
  const fakeInput = new El('input');
  const fakeTextarea = new El('textarea');
  const fakeEditable = new El('div');
  fakeEditable.setAttribute('contenteditable', 'true');
  document.activeElement = fakeInput;
  document.dispatchDocKey('b', fakeInput);
  document.activeElement = fakeTextarea;
  document.dispatchDocKey('x', fakeTextarea);
  document.activeElement = fakeEditable;
  document.dispatchDocKey('b', fakeEditable);
  await new Promise((r) => setTimeout(r, 10));
  out.ignoredInTypingTargets = fetchCalls.length === callsBeforeInput;

  // 5. B shortcut fires toggle-ab when no text input is focused
  document.activeElement = body;
  const bEvt = document.dispatchDocKey('b', body);
  await new Promise((r) => setTimeout(r, 10));
  out.bPrevented = bEvt.defaultPrevented;
  out.abModeAfterB = HX.scopedEdits.getState().ab_mode;

  // 6. X shortcut fires reject, logs undone, and hides Mark Review Bar
  const xEvt = document.dispatchDocKey('x', body);
  await new Promise((r) => setTimeout(r, 10));
  out.xPrevented = xEvt.defaultPrevented;
  out.activeAfterX = HX.scopedEdits.getState().active;
  out.reviewBarGoneAfterX = document.getElementById('hxScopedReviewBar') === null;
  out.undoneCount = HX.scopedEdits.getUndone().length;

  // 7. Re-open modal on track context -> defaults to 'track', switching to 'song' embeds explicit opt-in & UNDONE history
  HX.askAIForSelection({{ kind: 'track', track: {{ id: 't1', name: 'Bass' }} }});
  const pills2 = body.querySelectorAll('.hx-aai-scope-pill');
  out.trackDefaultChecked = pills2.map((p) => p.getAttribute('aria-checked'));
  pills2[2].click(); // explicitly opt in to Whole Song
  const input2 = document.getElementById('hxAskAiInput');
  input2.value = 'Warm master glue';
  document.getElementById('hxAskAiSend').click();
  await new Promise((r) => setTimeout(r, 10));
  out.songPromptWithUndone = askedPrompts[1];

  console.log(JSON.stringify(out));
}})().catch((err) => {{
  console.error(err);
  process.exit(1);
}});
"""
        res = _run_node_stdin(harness)
        self.assertEqual(res["pillCount"], 3)
        self.assertEqual(res["pillScopes"], ["moment", "track", "song"])
        self.assertEqual(res["defaultChecked"], ["true", "false", "false"])
        self.assertEqual(res["try3Pressed"], "true")
        self.assertIn("3 Variations", res["sendLabelTry3"])
        self.assertIn("[SCOPE: moment | BARS: 5-8 | TRACKS: Bass (t1) | TRY: 3 variations | UNDONE: none]", res["firstPrompt"])
        self.assertEqual(res["reachBadgeText"], "Scope clean")
        self.assertTrue(res["reachBadgeClean"])
        self.assertIn("After", res["abLabelAfter"])
        self.assertFalse(res["var1Disabled"])
        self.assertTrue(res["var2Disabled"])
        self.assertTrue(res["ignoredInTypingTargets"])
        self.assertTrue(res["bPrevented"])
        self.assertEqual(res["abModeAfterB"], "before")
        self.assertTrue(res["xPrevented"])
        self.assertFalse(res["activeAfterX"])
        self.assertTrue(res["reviewBarGoneAfterX"])
        self.assertEqual(res["undoneCount"], 1)
        self.assertEqual(res["trackDefaultChecked"], ["false", "true", "false"])
        self.assertIn("[SCOPE: song | BARS: all | TRACKS: all (explicit opt-in) | UNDONE: Add syncopated octave bounce]", res["songPromptWithUndone"])

    def test_css_is_safari15_safe_and_defines_scoped_review_classes(self):
        css = ASK_AI_CSS.read_text(encoding="utf-8")
        self.assertNotIn("color-mix(", css)
        for cls in (".hx-aai-scope-pill", ".hx-aai-try3", ".hx-scoped-bar", ".hx-scoped-reach.is-clean", ".hx-scoped-reach.is-warn"):
            self.assertIn(cls, css)


if __name__ == "__main__":
    unittest.main()
