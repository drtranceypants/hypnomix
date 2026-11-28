"""Tests for the Simple / Full layout switch in HypnoMix Studio (hypnomix/app/daw/)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class LayoutMarkupAndServer(unittest.TestCase):
    def test_switch_markup_and_aria(self):
        html = read("index.html")
        self.assertIn('id="layoutSwitch"', html)
        self.assertIn('role="group" aria-label="Layout"', html)
        self.assertIn('id="btnLayoutSimple" data-layout="simple" aria-pressed="false"', html)
        self.assertIn('id="btnLayoutFull" data-layout="full" aria-pressed="true"', html)
        self.assertIn('id="simpleNotice" role="status" hidden', html)

    def test_server_injects_teacher_flag_into_page(self):
        with mock.patch("hypnomix.app.daw._teacher_on", return_value=True):
            body = DW.page("tok123", "nonce123").decode("utf-8")
            self.assertIn('window.HX_TEACHER = "true" === "true";', body)
        with mock.patch("hypnomix.app.daw._teacher_on", return_value=False):
            body = DW.page("tok123", "nonce123").decode("utf-8")
            self.assertIn('window.HX_TEACHER = "false" === "true";', body)

    def test_first_look_tour_explains_layout_switch(self):
        js = read("js/tours.js")
        self.assertIn("layoutSwitch: markup('#layoutSwitch'", js)
        self.assertIn("id: 'layout', title: 'Simple and Full layouts', target: 'layoutSwitch'", js)
        self.assertIn("or in Simple layout", js)


@unittest.skipUnless(shutil.which("node"), "node is required for JS layout tests")
class LayoutBehaviorJS(unittest.TestCase):
    def _run_js(self, snippet):
        script = f"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

function makeEl(tag, attrs = {{}}) {{
  const el = {{
    tagName: tag.toUpperCase(),
    attrs: Object.assign({{}}, attrs),
    dataset: {{}},
    style: {{}},
    children: [],
    hidden: false,
    textContent: '',
    classList: {{
      _set: new Set(),
      add(...c) {{ c.forEach((x) => this._set.add(x)); }},
      remove(...c) {{ c.forEach((x) => this._set.delete(x)); }},
      toggle(c, f) {{ if (f === undefined) f = !this._set.has(c); if (f) this._set.add(c); else this._set.delete(c); }},
      contains(c) {{ return this._set.has(c); }},
    }},
    listeners: {{}},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return this.attrs[k] ?? null; }},
    hasAttribute(k) {{ return Object.prototype.hasOwnProperty.call(this.attrs, k); }},
    toggleAttribute(k, f) {{
      const on = f === undefined ? !this.hasAttribute(k) : !!f;
      if (on) this.attrs[k] = ''; else delete this.attrs[k];
    }},
    replaceChildren(...kids) {{ this.children = kids; this.textContent = kids.map((k) => typeof k === 'string' ? k : (k.textContent || '')).join(''); }},
    append(...kids) {{ this.children.push(...kids); }},
  }};
  return el;
}}

const store = new Map();
const localStorage = {{
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
}};

const appEl = makeEl('div');
const btnSimple = makeEl('button'); btnSimple.dataset.layout = 'simple';
const btnFull = makeEl('button'); btnFull.dataset.layout = 'full';
const browserEl = makeEl('aside');
const sessTab = makeEl('button'); sessTab.dataset.view = 'session';
const tempoBtn = makeEl('button');
const groupBtn = makeEl('button');
const noticeEl = makeEl('div');

const bySel = {{
  '#app': appEl,
  '#browser': browserEl,
  '#viewTabs [data-view="session"]': sessTab,
  '#tempoBtn': tempoBtn,
  '#groupBtn': groupBtn,
  '#simpleNotice': noticeEl,
}};

const HX = {{
  $: (s) => bySel[s] || null,
  $$: (s) => s === '#layoutSwitch button' ? [btnSimple, btnFull] : [],
  h: (spec, props, ...kids) => {{
    const el = makeEl('button', props || {{}});
    if (props && props.onclick) el.onclick = props.onclick;
    el.textContent = kids.join('');
    return el;
  }},
  emit: () => {{}},
  on: () => {{}},
  mcp: {{ connected: false }},
  mode: 'demo',
}};

const ctx = vm.createContext({{
  window: {{ HX, HX_TEACHER: false }},
  HX,
  localStorage,
  console,
}});
ctx.window = ctx;

vm.runInContext(fs.readFileSync({json.dumps(str(ROOT / "js/store.js"))}, 'utf8'), ctx);
""" + snippet
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=False)
        if r.returncode != 0:
            self.fail(f"node failed ({r.returncode}):\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}")
        return json.loads(r.stdout.strip())

    def test_default_by_teacher_mode_and_persistence(self):
        out = self._run_js("""
const res = {};
ctx.HX_TEACHER = true;
res.teacherDefault = HX.readLayout();
ctx.HX_TEACHER = false;
res.normalDefault = HX.readLayout();
HX.saveLayout('simple');
res.savedOverridesNormal = HX.readLayout();
ctx.HX_TEACHER = true;
HX.saveLayout('full');
res.savedOverridesTeacher = HX.readLayout();
console.log(JSON.stringify(res));
""")
        self.assertEqual(out["teacherDefault"], "simple")
        self.assertEqual(out["normalDefault"], "full")
        self.assertEqual(out["savedOverridesNormal"], "simple")
        self.assertEqual(out["savedOverridesTeacher"], "full")

    def test_switch_aria_hidden_inert_and_notice(self):
        # Extract the layout block from app.js and execute it against our harness
        app_js = read("js/app.js")
        m = re.search(r"(/\* ── layout \(Simple / Full\) ── \*/.*?HX\.\$\$\('#layoutSwitch button'\)\.forEach\([^\n]*\);)", app_js, re.S)
        self.assertIsNotNone(m, "layout block not found in app.js")
        layout_block = m.group(1)
        out = self._run_js("""
const S = HX.S, h = HX.h, app = appEl;
HX.setView = (v) => { S.ui.view = v; };
HX.groups = { list: [{ groupId: 'g1', name: 'Drums' }] };
HX.sidechain = { info: new Map([['t1|0', { sources: [{ trackId: 't2' }] }]]) };
""" + layout_block + """

HX.setLayout('simple');
const inSimple = {
  layout: S.ui.layout,
  simplePressed: btnSimple.getAttribute('aria-pressed'),
  fullPressed: btnFull.getAttribute('aria-pressed'),
  browserHidden: browserEl.hidden,
  browserInert: browserEl.hasAttribute('inert'),
  sessHidden: sessTab.hidden,
  sessInert: sessTab.hasAttribute('inert'),
  tempoHidden: tempoBtn.hidden,
  tempoInert: tempoBtn.hasAttribute('inert'),
  groupHidden: groupBtn.hidden,
  groupInert: groupBtn.hasAttribute('inert'),
  noticeHidden: noticeEl.hidden,
  noticeText: noticeEl.textContent,
};

// Click "Show everything" button inside the notice
const showBtn = noticeEl.children.find((c) => typeof c === 'object' && c.onclick);
showBtn.onclick();
const afterShowAll = {
  layout: S.ui.layout,
  simplePressed: btnSimple.getAttribute('aria-pressed'),
  fullPressed: btnFull.getAttribute('aria-pressed'),
  browserHidden: browserEl.hidden,
  browserInert: browserEl.hasAttribute('inert'),
  sessHidden: sessTab.hidden,
  sessInert: sessTab.hasAttribute('inert'),
  noticeHidden: noticeEl.hidden,
};

console.log(JSON.stringify({ inSimple, afterShowAll }));
""")
        s = out["inSimple"]
        self.assertEqual(s["layout"], "simple")
        self.assertEqual(s["simplePressed"], "true")
        self.assertEqual(s["fullPressed"], "false")
        self.assertTrue(s["browserHidden"])
        self.assertTrue(s["browserInert"])
        self.assertTrue(s["sessHidden"])
        self.assertTrue(s["sessInert"])
        self.assertTrue(s["tempoHidden"])
        self.assertTrue(s["tempoInert"])
        self.assertTrue(s["groupHidden"])
        self.assertTrue(s["groupInert"])
        self.assertFalse(s["noticeHidden"])
        self.assertIn("This session uses groups and sidechains:", s["noticeText"])
        self.assertIn("Show everything", s["noticeText"])

        f = out["afterShowAll"]
        self.assertEqual(f["layout"], "full")
        self.assertEqual(f["simplePressed"], "false")
        self.assertEqual(f["fullPressed"], "true")
        self.assertFalse(f["browserHidden"])
        self.assertFalse(f["browserInert"])
        self.assertFalse(f["sessHidden"])
        self.assertFalse(f["sessInert"])
        self.assertTrue(f["noticeHidden"])

    def test_notice_sees_takes_and_automation_in_their_real_stores(self):
        app_js = read("js/app.js")
        m = re.search(r"(/\* ── layout \(Simple / Full\) ── \*/.*?HX\.\$\$\('#layoutSwitch button'\)\.forEach\([^\n]*\);)", app_js, re.S)
        out = self._run_js("""
const S = HX.S, h = HX.h, app = appEl;
HX.setView = (v) => { S.ui.view = v; };
HX.takes = { data: { t1: { takes: [{ id: 'k1' }] } } };
HX.auto = { data: { t1: { lanes: { gain: { points: [{ t: 0, v: 0 }] }, pan_azimuth: { points: [{ t: 0, v: 0 }] } } } } };
HX.cues = { tracks: { t1: { playingSlot: -1, slots: { 0: { slot: 0, name: 'Loop' } }, name: 'Keys' } } };
""" + m.group(1) + """
console.log(JSON.stringify({ used: HX.simpleHiddenFeatures() }));
""")
        self.assertEqual(out["used"], ["takes", "cues", "automation"])

    def test_notice_sits_above_the_views_not_under_them(self):
        css = read("css/app.css")
        # the views are absolute with inset 0: the notice must be lifted over them and the views moved down in Simple
        self.assertRegex(css, r"\.simple-notice \{[^}]*position: absolute;[^}]*z-index: 2;")
        self.assertIn('.app[data-layout="simple"] .main > .view { top: 30px; }', css)
        app_js = read("js/app.js")
        self.assertIn("HX.on('cues-structure', () => HX.syncSimpleNotice());", app_js)
        auto_js = read("js/automation.js")
        # a tempo track left shown in Full is not drawn in Simple (its button is hidden there)
        self.assertIn("A.tempo.shown && !(HX.isSimple && HX.isSimple())", auto_js)
        self.assertIn("if (!A.tempo.shown || (HX.isSimple && HX.isSimple())) return [];", auto_js)


if __name__ == "__main__":
    unittest.main()
