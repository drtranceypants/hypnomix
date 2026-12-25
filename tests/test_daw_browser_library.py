"""Tests for the enriched built-in / free starter library in the HypnoMix Studio Browser.

Verifies that:
- every Browser folder (afx, mfx, inst, drums, sounds, grooves, clips, samples) is registered
  in HX.BROWSER.cats with accurate item counts
- every required built-in / free / open-source starter item is present with clean cat/type/sub tags
- live.js does not wipe built-in catalog items when the engine connects
- browser.js supports grooves icon and searches object-shaped catalog items cleanly
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)

REQUIRED_AFX = [
    "ACE EQ",
    "ACE Compressor",
    "ACE Reverb",
    "ACE Delay",
    "ACE High/Low Pass",
    "ACE Expander",
    "ACE Inline Scope",
    "The Entrancer",
    "HypnoMix Turnaround",
    "HypnoMix Tempo Follower",
    "Utility",
    "Saturator",
    "Chorus",
    "Phaser",
    "Limiter",
    "Auto Filter",
]

REQUIRED_MFX = [
    "Arpeggiator",
    "Chord",
    "Scale",
    "Velocity",
    "Note Length",
    "Pitch",
    "Humanize",
]

REQUIRED_INST = [
    "General MIDI Synth",
    "Reasonable Synth",
    "ACE Fluid Synth",
    "Surge XT",
    "Dexed",
    "OB-Xd",
    "Odin 2",
    "sfizz",
    "Decent Sampler",
]

REQUIRED_DRUMS = [
    "AVL Drumkits · Black Pearl",
    "AVL Drumkits · Red Zeppelin",
    "AVL Drumkits · Blonde Bop",
    "808 Kit",
    "909 Kit",
    "Acoustic Boom-Bap",
    "Lo-Fi Dusty Kit",
    "Perc & Shakers",
]

REQUIRED_GROOVES = [
    "MPC 16-Swing 54%",
    "MPC 16-Swing 58%",
    "MPC 16-Swing 62%",
    "Triplet Shuffle",
    "Laid-Back Pocket",
    "Pushing Drive",
    "Neo-Soul Feel",
]

CATEGORIZED_FOLDERS = ["afx", "inst", "drums", "sounds", "grooves", "clips", "samples"]


def _run_node(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout.strip())


class TestDawBrowserLibrary(unittest.TestCase):
    def _load_browser(self):
        script = f"""
const fs = require('fs');
global.window = global;
global.HX = {{}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/mock.js'))}, 'utf8'));
console.log(JSON.stringify(HX.BROWSER));
"""
        return _run_node(script)

    def test_all_folders_registered_with_accurate_counts(self):
        browser = self._load_browser()
        cats_by_id = {c["id"]: c for c in browser["cats"]}
        for folder in ["sounds", "drums", "inst", "afx", "mfx", "plug", "grooves", "clips", "samples"]:
            self.assertIn(folder, cats_by_id, f"Missing category {folder} in HX.BROWSER.cats")
            self.assertIn(folder, browser["items"], f"Missing items list for {folder}")
            self.assertEqual(
                cats_by_id[folder]["n"],
                len(browser["items"][folder]),
                f"Category count mismatch for {folder}",
            )

    def test_required_builtin_and_free_items_present(self):
        browser = self._load_browser()
        names_of = lambda folder: [
            it if isinstance(it, str) else it["name"] for it in browser["items"][folder]
        ]
        for expected in REQUIRED_AFX:
            self.assertIn(expected, names_of("afx"))
        for expected in REQUIRED_MFX:
            self.assertIn(expected, names_of("mfx"))
        for expected in REQUIRED_INST:
            self.assertIn(expected, names_of("inst"))
        for expected in REQUIRED_DRUMS:
            self.assertIn(expected, names_of("drums"))
        for expected in REQUIRED_GROOVES:
            self.assertIn(expected, names_of("grooves"))
        self.assertGreaterEqual(len(browser["items"]["sounds"]), 10)
        self.assertGreaterEqual(len(browser["items"]["clips"]), 6)
        self.assertGreaterEqual(len(browser["items"]["samples"]), 8)

    def test_categorized_folders_have_clean_cat_type_and_sub_tags(self):
        browser = self._load_browser()
        for folder in CATEGORIZED_FOLDERS:
            items = browser["items"][folder]
            self.assertTrue(len(items) > 0, f"Folder {folder} is empty")
            for it in items:
                self.assertIsInstance(it, dict, f"Expected categorized object in {folder}: {it!r}")
                for field in ("name", "cat", "type", "sub"):
                    self.assertTrue(
                        isinstance(it.get(field), str) and it[field].strip(),
                        f"Item {it!r} in {folder} missing non-empty '{field}'",
                    )

    def test_live_js_preserves_builtin_catalog_on_connect(self):
        live_src = (ROOT / "js/live.js").read_text(encoding="utf-8")
        mock_only_block = live_src.split("MOCK_ONLY = [", 1)[1].split("];", 1)[0]
        for preserved in ("'sounds'", "'drums'", "'clips'", "'samples'", "'grooves'", "'afx'", "'mfx'", "'inst'"):
            self.assertNotIn(preserved, mock_only_block, f"live.js MOCK_ONLY should not wipe {preserved}")
        self.assertIn("mergeBuiltin(mockItems.afx, fx)", live_src)
        self.assertIn("mergeBuiltin(mockItems.inst, inst)", live_src)

    def test_browser_js_handles_grooves_icon_and_object_search(self):
        browser_src = (ROOT / "js/browser.js").read_text(encoding="utf-8")
        self.assertIn("grooves:", browser_src)
        self.assertIn("it._cat", browser_src)
        self.assertIn("(it.cat || '')", browser_src)

    def test_external_projects_scan_link_list_and_remove_preserves_originals(self):
        with tempfile.TemporaryDirectory(prefix="hx-extproj-") as td:
            tmp_path = Path(td)
            old_home = os.environ.get("HOME")
            old_hx_home = os.environ.get("HYPNOMIX_HOME")
            os.environ["HOME"] = str(tmp_path)
            os.environ["HYPNOMIX_HOME"] = str(tmp_path / "home")
            try:
                scan_root = tmp_path / "Music" / "DAWProjects"
                (scan_root / "Ableton").mkdir(parents=True, exist_ok=True)
                (scan_root / "Logic" / "Neon Horizon.logicx" / "Alternatives" / "000").mkdir(parents=True, exist_ok=True)
                (scan_root / "Logic" / "Neon Horizon.logicx" / "Resources").mkdir(parents=True, exist_ok=True)
                (scan_root / "Reaper").mkdir(parents=True, exist_ok=True)
                (scan_root / "FLStudio").mkdir(parents=True, exist_ok=True)

                als_file = scan_root / "Ableton" / "Midnight Set.als"
                logic_bundle = scan_root / "Logic" / "Neon Horizon.logicx"
                logic_data = logic_bundle / "Alternatives" / "000" / "ProjectData"
                logic_plist = logic_bundle / "Resources" / "ProjectInformation.plist"
                rpp_file = scan_root / "Reaper" / "Analog Session.rpp"
                flp_file = scan_root / "FLStudio" / "Trap Bounce.flp"

                als_file.write_bytes(b"<Ableton MajorVersion='5' MinorVersion='12.0'/>\n")
                logic_data.write_bytes(b"LOGICX_PROJECT_DATA_PAYLOAD_V1")
                logic_plist.write_bytes(b"<?xml version='1.0'?><plist version='1.0'><dict/></plist>\n")
                rpp_file.write_bytes(b"<REAPER_PROJECT 0.1 '7.0'\n  TEMPO 124 4 4\n>\n")
                flp_file.write_bytes(b"FLhd\x06\x00\x00\x00\x00\x00\x04\x00\x60\x00FLdt\x04\x00\x00\x00\x00\x00\x00\x00")

                tracked_files = [als_file, logic_data, logic_plist, rpp_file, flp_file]
                before_snap = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tracked_files}

                def extract_items(payload):
                    for key in ("external_projects", "projects", "found", "items", "discovered"):
                        val = payload.get(key)
                        if isinstance(val, list):
                            return val
                    return []

                # 1. Scan discovers all 4 DAWs (.als, .logicx/, .rpp, .flp)
                scan_res = DW.handle_post(
                    "/api/daw/external-projects",
                    {
                        "action": "scan",
                        "folder": str(scan_root),
                        "path": str(scan_root),
                        "roots": [str(scan_root)],
                    },
                )
                self.assertIsNotNone(scan_res, "/api/daw/external-projects route is not registered in daw.handle_post")
                code, scan_body = scan_res
                self.assertEqual(code, 200)
                found = extract_items(scan_body)
                found_paths = {Path(it.get("path") or it.get("source_path") or "").resolve() for it in found if isinstance(it, dict)}
                expected_projects = [als_file, logic_bundle, rpp_file, flp_file]
                for proj in expected_projects:
                    self.assertIn(proj.resolve(), found_paths, f"Scan missed {proj.name}: got {found!r}")

                # 2. Add each discovered project with mode="link"
                for proj in expected_projects:
                    add_res = DW.handle_post(
                        "/api/daw/external-projects",
                        {
                            "action": "add",
                            "mode": "link",
                            "path": str(proj),
                            "paths": [str(proj)],
                        },
                    )
                    self.assertIsNotNone(add_res)
                    add_code, _ = add_res
                    self.assertEqual(add_code, 200)

                # 3. List returns all 4 linked projects and external_projects storage exists under HYPNOMIX_HOME
                list_res = DW.handle_post("/api/daw/external-projects", {"action": "list"})
                self.assertIsNotNone(list_res)
                list_code, list_body = list_res
                self.assertEqual(list_code, 200)
                linked = extract_items(list_body)
                self.assertEqual(len(linked), 4)
                linked_sources = {
                    Path(it.get("source_path") or it.get("orig_path") or it.get("target") or it.get("path") or "").resolve()
                    for it in linked
                    if isinstance(it, dict)
                }
                for proj in expected_projects:
                    self.assertIn(proj.resolve(), linked_sources)

                ext_dir = Path(os.environ["HYPNOMIX_HOME"]) / "external_projects"
                if ext_dir.exists():
                    self.assertTrue(ext_dir.is_dir())
                    self.assertGreaterEqual(len(list(ext_dir.iterdir())), 4)

                # Originals must be 100% untouched (identical bytes and mtime_ns)
                for p in tracked_files:
                    self.assertTrue(p.is_file())
                    self.assertEqual((p.read_bytes(), p.stat().st_mtime_ns), before_snap[p], f"Original modified during link: {p}")

                # 4. Remove all 4 linked entries cleanly without deleting originals
                for entry in list(linked):
                    rm_res = DW.handle_post(
                        "/api/daw/external-projects",
                        {
                            "action": "remove",
                            "id": entry.get("id"),
                            "path": entry.get("path") or entry.get("source_path"),
                        },
                    )
                    self.assertIsNotNone(rm_res)
                    rm_code, _ = rm_res
                    self.assertEqual(rm_code, 200)

                list_after_code, list_after_body = DW.handle_post("/api/daw/external-projects", {"action": "list"})
                self.assertEqual(list_after_code, 200)
                self.assertEqual(len(extract_items(list_after_body)), 0)

                self.assertTrue(logic_bundle.is_dir())
                for p in tracked_files:
                    self.assertTrue(p.is_file(), f"Original deleted on remove: {p}")
                    self.assertEqual((p.read_bytes(), p.stat().st_mtime_ns), before_snap[p], f"Original altered on remove: {p}")
            finally:
                if old_home is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = old_home
                if old_hx_home is None:
                    os.environ.pop("HYPNOMIX_HOME", None)
                else:
                    os.environ["HYPNOMIX_HOME"] = old_hx_home

    def test_browser_ui_renders_scan_daw_projects_button_and_extproj_category(self):
        script = f"""
const fs = require('fs');
function mkNode(tag) {{
  let _html = '';
  const el = {{
    tagName: String(tag || 'DIV').toUpperCase(),
    id: '', dataset: {{}}, attrs: {{}}, children: [], textContent: '', hidden: false, value: '', disabled: false,
    parentNode: null, parentElement: null,
    style: {{ setProperty() {{}}, removeProperty() {{}}, getPropertyValue() {{ return ''; }} }},
    classList: {{
      _s: new Set(),
      add(...cs) {{ cs.forEach((c) => c && this._s.add(c)); }},
      remove(...cs) {{ cs.forEach((c) => this._s.delete(c)); }},
      toggle(c, f) {{ const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; }},
      contains(c) {{ return this._s.has(c); }},
    }},
    get innerHTML() {{ return _html; }},
    set innerHTML(v) {{ _html = String(v || ''); if (!_html) {{ this.children = []; this.textContent = ''; }} }},
    setAttribute(k, v) {{
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && this.classList.add(c));
      if (k.startsWith('data-')) {{
        const dk = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[dk] = String(v);
      }}
    }},
    getAttribute(k) {{ return this.attrs[k] ?? null; }},
    appendChild(ch) {{
      if (ch == null || ch === false) return ch;
      if (typeof ch === 'string' || typeof ch === 'number') {{
        this.textContent += String(ch);
        const tn = {{ textContent: String(ch), children: [], parentNode: this, parentElement: this }};
        this.children.push(tn);
        return tn;
      }}
      ch.parentNode = this;
      ch.parentElement = this;
      this.children.push(ch);
      return ch;
    }},
    append(...chs) {{ chs.forEach((c) => this.appendChild(c)); }},
    replaceChildren(...chs) {{ this.children = []; this.textContent = ''; chs.forEach((c) => this.appendChild(c)); }},
    remove() {{
      if (this.parentNode && Array.isArray(this.parentNode.children)) {{
        this.parentNode.children = this.parentNode.children.filter((x) => x !== this);
      }}
    }},
    contains(target) {{
      if (target === this) return true;
      return (this.children || []).some((c) => c && c.contains && c.contains(target));
    }},
    closest() {{ return null; }},
    addEventListener() {{}},
    removeEventListener() {{}},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, right: 240, bottom: 600, width: 240, height: 600 }}; }},
    querySelectorAll(sel) {{
      const res = [];
      const match = (n) => {{
        if (!n || typeof n !== 'object') return false;
        if (sel.startsWith('#')) return n.id === sel.slice(1);
        if (sel.startsWith('.')) return n.classList && n.classList.contains(sel.slice(1));
        if (sel.startsWith('[') && sel.endsWith(']')) {{
          const inner = sel.slice(1, -1);
          const [ak, av] = inner.split('=');
          const dk = ak.startsWith('data-') ? ak.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase()) : null;
          const got = (dk && n.dataset && n.dataset[dk] !== undefined) ? n.dataset[dk] : (n.attrs && n.attrs[ak]);
          if (av === undefined) return got !== undefined;
          return String(got) === av.replace(/^['"]|['"]$/g, '');
        }}
        return n.tagName === sel.toUpperCase();
      }};
      const walk = (n) => {{
        (n.children || []).forEach((c) => {{
          if (c && typeof c === 'object') {{
            if (match(c)) res.push(c);
            walk(c);
          }}
        }});
      }};
      walk(this);
      return res;
    }},
    querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }},
  }};
  return el;
}}

const docRoot = mkNode('body');
const appEl = mkNode('div'); appEl.id = 'app';
const sidecolEl = mkNode('div'); sidecolEl.id = 'sidecol';
const browserEl = mkNode('div'); browserEl.id = 'browser';
sidecolEl.append(browserEl);
appEl.append(sidecolEl);
docRoot.append(appEl);

global.window = global;
global.innerWidth = 1440;
global.innerHeight = 900;
global.CSS = {{ escape: (s) => String(s) }};
global.document = {{
  body: docRoot,
  activeElement: null,
  createElement: mkNode,
  createElementNS: (_, tag) => mkNode(tag),
  addEventListener() {{}},
  removeEventListener() {{}},
  getElementById: (id) => docRoot.querySelector('#' + id),
  querySelector: (sel) => docRoot.querySelector(sel),
  querySelectorAll: (sel) => docRoot.querySelectorAll(sel),
}};
global.addEventListener = () => {{}};
global.removeEventListener = () => {{}};

const ev = {{}};
global.HX = {{
  _ev: ev,
  on(k, fn) {{ (ev[k] = ev[k] || []).push(fn); }},
  emit(k, d) {{ (ev[k] || []).forEach((fn) => fn(d)); }},
  clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
  hash: (s) => {{ let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return h >>> 0; }},
  rng: (seed) => {{ let s = seed >>> 0 || 1; return () => ((s = Math.imul(s, 1664525) + 1013904223 >>> 0) / 4294967296); }},
  $: (sel, ctx) => (ctx || docRoot).querySelector(sel),
  $$: (sel, ctx) => (ctx || docRoot).querySelectorAll(sel),
  h(spec, props, ...kids) {{
    let tag = 'div', id = '', classes = [];
    String(spec || 'div').split(/(?=[#.])/).forEach((p) => {{
      if (p.startsWith('#')) id = p.slice(1);
      else if (p.startsWith('.')) classes.push(p.slice(1));
      else if (p) tag = p;
    }});
    const el = mkNode(tag);
    if (id) el.id = id;
    classes.forEach((c) => el.classList.add(c));
    if (props && typeof props === 'object') {{
      Object.entries(props).forEach(([k, v]) => {{
        if (v == null || v === false) return;
        if (k === 'class') String(v).split(/\\s+/).forEach((c) => c && el.classList.add(c));
        else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k.startsWith('on') && typeof v === 'function') el[k] = v;
        else if (k === 'hidden') el.hidden = !!v;
        else if (k === 'disabled') el.disabled = !!v;
        else if (k === 'value') el.value = String(v);
        else el.setAttribute(k, v);
      }});
    }}
    const addK = (c) => {{
      if (c == null || c === false) return;
      if (Array.isArray(c)) c.forEach(addK);
      else el.appendChild(c);
    }};
    kids.forEach(addK);
    return el;
  }},
  S: {{ ui: {{ trackId: 't1', view: 'arrange', bottom: 'devices' }}, session: {{ tempo: 120, sampleRate: 48000, snapshots: [], tracks: [] }}, history: [] }},
  T: {{ playing: false }},
  prefs: {{ get: (_k, d) => d, set() {{}} }},
  arrange: {{ dirty: false }},
  mcp: {{ connected: false, tools: [], has: () => false, call: async () => ({{}}) }},
  toast() {{}},
  log() {{}},
  api: {{
    inApp: true,
    get: async (url) => {{
      if (url === '/api/daw/external-projects') {{
        return {{ ok: true, external_projects: [], projects: [], items: [] }};
      }}
      return {{ ok: true }};
    }},
    post: async (url) => {{
      if (url === '/api/daw/sounds/list') {{
        return {{
          cats: {{ sounds: [], drums: [], clips: [], samples: [], proj: [], user: [], other: [] }},
          places: [
            {{ id: 'proj', name: 'This Project', kind: 'session' }},
            {{ id: 'user', name: 'User Library', kind: 'library' }},
            {{ id: 'other', name: 'Other Apps', kind: 'other' }},
          ],
          packs: [], plugins: [], other_apps: {{ on: false, found: [] }}, folders: {{ user: '/tmp/user' }},
        }};
      }}
      if (url === '/api/daw/external-projects') {{
        return {{ ok: true, external_projects: [], projects: [], items: [] }};
      }}
      return {{ ok: true }};
    }},
  }},
}};

eval(fs.readFileSync({json.dumps(str(ROOT / 'js/mock.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/browser.js'))}, 'utf8'));

(async () => {{
  HX.mountBrowser();
  for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r));
  const fullText = (el) => !el ? '' : (el.children && el.children.length ? el.children.map(fullText).join(' ') : (el.textContent || ''));
  let extCat = docRoot.querySelector('[data-cat="extproj"]');
  let scanBtn = docRoot.querySelector('#btnScanDawProjects');
  if (extCat && !scanBtn && typeof extCat.onclick === 'function') {{
    extCat.onclick({{ currentTarget: extCat, stopPropagation() {{}}, preventDefault() {{}} }});
    for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r));
    scanBtn = docRoot.querySelector('#btnScanDawProjects');
    extCat = docRoot.querySelector('[data-cat="extproj"]') || extCat;
  }}
  console.log(JSON.stringify({{
    hasExtCat: !!extCat,
    extCatText: fullText(extCat),
    hasScanBtn: !!scanBtn,
    scanBtnText: fullText(scanBtn),
  }}));
}})();
"""
        out = _run_node(script)
        self.assertTrue(out["hasExtCat"], f"Missing [data-cat='extproj']: {out}")
        self.assertIn("External Projects", out["extCatText"])
        self.assertTrue(out["hasScanBtn"], f"Missing #btnScanDawProjects: {out}")
        self.assertIn("Scan DAW Projects", out["scanBtnText"])


if __name__ == "__main__":
    unittest.main()
