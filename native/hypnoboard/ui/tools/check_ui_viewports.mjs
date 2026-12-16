#!/usr/bin/env node
/*
 * HypnoBoard UI — four-viewport visual + interaction check (ui-artisan's own gate; the locked
 * gate is tests/test_hb_ui_geometry.mjs). Zero npm deps: local http server + headless Chrome over CDP.
 *
 * Viewports 960x380, 1240x460, 1440x520, 1600x540. For each:
 *   - 0 console errors / exceptions / missing files
 *   - top rail never overflows (scrollWidth <= clientWidth) and no rail control is clipped
 *   - 0 clipped button/pill/badge text, 0 sibling overlaps (pedals, knobs, buttons), no page overflow
 *   - every block (68) renders on a board and in the Pedal Vault
 *   - Iteration 4 faces: Dimension mode buttons, EP toggle, SansBass drive LED bar, Microcosm matrix
 *   - Iteration 5: the eight new enclosures (43..50) on one board, clean; Synth-9 waveform buttons,
 *     Space Echo mode dial, Bus Glue GR needle, Butler tube glow, Ring Thing carrier LED rate;
 *     Preset Favorites (star, Favorites filter, kept across reloads); Inspire Me rigs (4-6 blocks,
 *     one amp, drive before amp, time FX last); keyboard shortcuts (Cmd/Ctrl+K and / open search,
 *     [ / ] step presets but not while typing, Escape closes Mod-Shop / Vault / tuner / browser)
 *   - Iteration 6: the ten new enclosures (51..60) on boards, clean; King of Tone BOOST stomp,
 *     Harmonic Percolator toggle, Seek-Wah step LEDs, SuperEgo FREEZE hold, Cab Studio IR badge +
 *     Mod-Shop "Load .wav"; patch cable styles (4, saved across reloads, cables redrawn);
 *     Vault search (filters, empty state, Enter adds the first match); live activity glow on
 *     the jacks and engaged pedals (on above 0.02 peak, off when silent, bypassed pedals stay dark)
 *   - Iteration 7: the eight new enclosures (61..68) on one board, clean; Echoplex tape head
 *     follows Time, Plate damper follows Damping, Uber-Gain channel LED flips with the engine,
 *     Flip-Top crest; Mod-Shop expression pedal (CC#11) on cry_wah, pitch_wham, rotary_cab,
 *     slow_gear and q_tron sends setGlobal expression 0..1, Release sends -1, telemetry.expr paints
 *   - deck finish switcher (4 finishes, saved across reloads, rail still fits)
 *   - Preset Browser footer: User preset save / load / delete, board JSON export / import,
 *     footer + JSON drawer hit-testable and unclipped; __hbAssetResult / __hbFileLoaded parity
 *   - NAM Neural Rig Mod-Shop: inside the viewport, loaders hit-testable, filename badge not clipped
 *   - tuner popover inside the viewport and clear of the rail
 *   - knob double-click glides back to default; Shift-drag is 4x finer; value pill shows while
 *     dragging, does not cover the knob, and hides on release
 *   - A/B compare restores each rig exactly
 *
 * Usage: node native/hypnoboard/ui/tools/check_ui_viewports.mjs [--shots <dir>]
 */
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const UI_DIR = path.resolve(HERE, '..');
const CHROME = process.env.HB_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const ai = process.argv.indexOf('--shots');
const SHOTS = ai > 0 ? path.resolve(process.argv[ai + 1]) : null;
const VIEWPORTS = [[960, 380], [1240, 460], [1440, 520], [1600, 540]].filter(([w, h]) => !process.env.HB_VP || process.env.HB_VP.split(",").includes(`${w}x${h}`)); // HB_VP=1240x460 to iterate on one size
const NEW_IDS = ['dumble_ods', 'orange_rock', 'bass_di', 'ep_preamp', 'chainsaw_hm', 'micro_gran', 'arcade_crush', 'dim_rack'];
const NEW5 = ['soldano_100', 'hiwatt_100', 'tube_driver', 'octave_fuzz', 'synth_9', 'ring_thing', 'space_echo', 'bus_glue'];
const NEW6 = ['peavey_5150', 'tweed_champ', 'friedman_be', 'king_tone', 'harm_perc', 'slow_gear', 'seek_wah', 'vb20_vib', 'freeze_pad', 'cab_studio'];
const NEW7 = ['bassman_59', 'bogner_ub', 'ampeg_b15', 'zen_drive', 'treble_boost', 'q_tron', 'ep3_echo', 'plate_140'];
const N_BLOCKS = 68;
const SHOWCASE6 = `(() => { const H = HypnoBoard; H.getState().rows.flat().forEach((id) => H.remove(id));
  ['king_tone','peavey_5150','harm_perc','tweed_champ'].forEach((m) => H.add(m, 0));
  ['slow_gear','seek_wah','friedman_be','vb20_vib','freeze_pad'].forEach((m) => H.add(m, 1)); })()`;
const SHOWCASE6B = `(() => { const H = HypnoBoard; H.getState().rows.flat().forEach((id) => H.remove(id));
  ['harm_perc','cab_studio','king_tone','freeze_pad'].forEach((m) => H.add(m, 0));
  ['slow_gear','tweed_champ','seek_wah','vb20_vib'].forEach((m) => H.add(m, 1)); })()`;
const SHOWCASE7 = `(() => { const H = HypnoBoard; H.getState().rows.flat().forEach((id) => H.remove(id));
  ['zen_drive','bassman_59','treble_boost','bogner_ub'].forEach((m) => H.add(m, 0));
  ['q_tron','ampeg_b15','ep3_echo','plate_140'].forEach((m) => H.add(m, 1)); })()`;
const SHOWCASE5 = `(() => { const H = HypnoBoard; H.getState().rows.flat().forEach((id) => H.remove(id));
  ['tube_driver','soldano_100','hiwatt_100','octave_fuzz'].forEach((m) => H.add(m, 0));
  ['synth_9','ring_thing','space_echo','bus_glue'].forEach((m) => H.add(m, 1)); })()`;
const SHOWCASE = `(() => { const H = HypnoBoard; H.getState().rows.flat().forEach((id) => H.remove(id));
  ['dumble_ods','ep_preamp','chainsaw_hm','orange_rock'].forEach((m) => H.add(m, 0));
  ['bass_di','micro_gran','arcade_crush','dim_rack'].forEach((m) => H.add(m, 1)); })()`;

let passed = 0, failed = 0;
function check(name, ok, detail = '') {
  if (ok) passed++; else failed++;
  console.log(`  ${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png' };
const missing = [];
const srv = http.createServer((req, res) => {
  const u = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  const p = path.normalize(path.join(UI_DIR, u === '/' ? 'index.html' : u));
  if (!p.startsWith(UI_DIR)) { res.writeHead(403); return res.end(); }
  fs.readFile(p, (err, data) => {
    if (err) { if (!u.endsWith('favicon.ico')) missing.push(u); res.writeHead(404); return res.end(); }
    res.writeHead(200, { 'Content-Type': MIME[path.extname(p)] || 'application/octet-stream', 'Cache-Control': 'no-store' });
    res.end(data);
  });
});
await new Promise((r) => srv.listen(0, '127.0.0.1', r));
const BASE = `http://127.0.0.1:${srv.address().port}/index.html`;

const prof = fs.mkdtempSync(path.join(os.tmpdir(), 'hb-vp-chrome-'));
const proc = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${prof}`, '--no-first-run',
  '--no-default-browser-check', '--disable-extensions', '--hide-scrollbars', '--mute-audio', '--force-color-profile=srgb', 'about:blank'],
  { stdio: ['ignore', 'ignore', 'pipe'] });
const wsUrl = await new Promise((resolve, reject) => {
  let buf = '';
  const to = setTimeout(() => reject(new Error('Chrome DevTools timeout')), 20000);
  proc.stderr.on('data', (d) => { buf += d; const m = buf.match(/DevTools listening on (ws:\/\/\S+)/); if (m) { clearTimeout(to); resolve(m[1]); } });
});
const ws = new WebSocket(wsUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
let mid = 0; const pend = new Map(); const listeners = [];
ws.onmessage = (ev) => {
  const m = JSON.parse(ev.data);
  if (m.id && pend.has(m.id)) { const { res, rej } = pend.get(m.id); pend.delete(m.id); m.error ? rej(new Error(m.error.message)) : res(m.result); }
  else if (m.method) listeners.forEach((l) => l(m));
};
const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
  const id = ++mid; pend.set(id, { res, rej });
  ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
});

/* In-page probe: clipped text, overlaps, rail fit, page overflow. */
const PROBE = () => {
  const vis = (el) => {
    const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return false;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) { const cs = getComputedStyle(e);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false; }
    return true;
  };
  const lab = (el) => `${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}.${String(el.className).trim().split(/\s+/)[0] || ''} "${(el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 28)}"`;
  const inter = (a, b) => { const x = Math.min(a.right, b.right) - Math.max(a.left, b.left), y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top); return x > 1 && y > 1 ? x * y : 0; };
  const out = { clipped: [], overlaps: [], rail: null, page: null, svg0: [], hits: [] };
  const popup = '#hbModShop, #hbTunerPop, #hbPresetBrowser, #hbVault';
  document.querySelectorAll('button, .hb-pill, .hb-chip, [role="button"], [class*="pill"], [class*="chip"], [class*="badge"], .hb-seg7-val, .hb-klabel, .hb-name, .hb-sub, .hb-fs-label, .hb-lamp-mode, .hb-rotor-speed, .hb-nam-file, .hb-file-name, .hb-tip, .hb-dial-mode, .hb-dial-lbl, .hb-tube-lbl, .hb-pb-favbtn, .hb-pb-inspire')
    .forEach((el) => {
      if (!vis(el) || !el.textContent.trim()) return;
      const cs = getComputedStyle(el);
      if (cs.overflowX === 'auto' || cs.overflowX === 'scroll') return;
      if (el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0) out.clipped.push(`${lab(el)} ${el.scrollWidth}>${el.clientWidth}`);
    });
  // text that overruns its pedal enclosure (names, subs, labels)
  document.querySelectorAll('.hb-pedal .hb-name, .hb-pedal .hb-sub, .hb-pedal .hb-klabel, .hb-pedal .hb-fs-label').forEach((t) => {
    if (!vis(t)) return;
    const enc = t.closest('.hb-enc').getBoundingClientRect(), r = t.getBoundingClientRect();
    if (r.left < enc.left - 1 || r.right > enc.right + 1) out.clipped.push(`${lab(t)} overruns its enclosure`);
  });
  const pairs = (els, kind) => { for (let i = 0; i < els.length; i++) for (let j = i + 1; j < els.length; j++) {
    const a = els[i], b = els[j]; if (a.contains(b) || b.contains(a)) continue;
    const ar = inter(a.getBoundingClientRect(), b.getBoundingClientRect()); if (ar > 0) out.overlaps.push(`${kind}: ${lab(a)} x ${lab(b)} (${Math.round(ar)}px²)`); } };
  const pedals = [...document.querySelectorAll('.hb-deck .hb-pedal')].filter(vis);
  pairs(pedals, 'pedal');
  pedals.forEach((p) => {
    pairs([...p.querySelectorAll('.hb-knob, .hb-fader, [role="slider"]')].filter(vis), 'knob');
    pairs([...p.querySelectorAll('.hb-knobs, .hb-deco, .hb-silk, .hb-foot, .hb-top, .hb-amp-panel, .hb-amp-grille, .hb-amp-top')].filter(vis), 'face');
    // knob labels must not sit under a face part (grille, screen, lamp, name plate, footswitch)
    const parts = [...p.querySelectorAll('.hb-deco, .hb-silk, .hb-foot, .hb-amp-grille')].filter(vis);
    p.querySelectorAll('.hb-klabel').forEach((l) => { if (!vis(l)) return; const lr = l.getBoundingClientRect();
      parts.forEach((q) => { if (!q.contains(l) && inter(lr, q.getBoundingClientRect()) > 0) out.overlaps.push(`label: ${lab(l)} x ${lab(q)} dy=${(Math.min(lr.bottom, q.getBoundingClientRect().bottom) - Math.max(lr.top, q.getBoundingClientRect().top)).toFixed(1)}/${lr.height.toFixed(1)}`); }); });
    // name / subtitle must sit inside the rounded enclosure (corner clipping)
    const enc = p.querySelector('.hb-enc'), er = enc.getBoundingClientRect(), rad = parseFloat(getComputedStyle(enc).borderBottomLeftRadius) || 0;
    p.querySelectorAll('.hb-name, .hb-sub').forEach((t) => { if (!vis(t) || rad < 20) return; const r = t.getBoundingClientRect();
      const ry = parseFloat((getComputedStyle(enc).borderBottomLeftRadius.split(' ')[1]) || rad); const rx = rad;
      const dy = Math.max(0, r.bottom - (er.bottom - ry)) / ry, dxL = Math.max(0, (er.left + rx) - r.left) / rx;
      if (dy > 0 && dxL > 0 && dxL * dxL + dy * dy > 1) out.clipped.push(`${lab(t)} cut by rounded corner`); });
    p.querySelectorAll('.hb-knob, .hb-fader, button').forEach((k) => {
      if (!vis(k)) return; const r = k.getBoundingClientRect(); const h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      if (!h || !(h === k || k.contains(h))) out.hits.push(`${lab(k)} covered by ${h ? lab(h) : 'null'}`);
    });
  });
  pairs([...document.querySelectorAll('button')].filter((b) => vis(b) && !b.closest(popup)), 'button');
  const rail = document.getElementById('hbRail');
  const rr = rail.getBoundingClientRect();
  const railOut = [...rail.querySelectorAll('button, label, .hb-group, .hb-seg, .hb-badge')].filter(vis)
    .filter((e) => { const r = e.getBoundingClientRect(); return r.right > rr.right + 0.5 || r.left < rr.left - 0.5; }).map(lab);
  out.rail = { sw: rail.scrollWidth, cw: rail.clientWidth, out: railOut, name: document.getElementById('hbPresetName').textContent };
  out.page = { sw: document.documentElement.scrollWidth, sh: document.documentElement.scrollHeight, iw: innerWidth, ih: innerHeight };
  document.querySelectorAll('svg').forEach((s) => { if (!s.closest('.hb-defs') && s.parentElement && vis(s.parentElement)) { const r = s.getBoundingClientRect();
    if (getComputedStyle(s).display !== 'none' && (r.width < 1 || r.height < 1)) out.svg0.push(lab(s.parentElement)); } });
  return out;
};

const CARD_PROBE = (sel) => {
  const card = document.querySelector(sel);
  if (!card || card.hidden) return { open: false };
  const r = card.getBoundingClientRect();
  const misses = [], clipped = [];
  card.querySelectorAll('button, [role="slider"], .hb-file-name').forEach((c) => {
    const cr = c.getBoundingClientRect();
    if (cr.width < 1) return;
    if (cr.bottom > r.bottom || cr.top < r.top) return; // scrolled out of the card
    // half-scrolled rows inside a scrolling list (centre outside the list's visible box) are not "covered"
    let sc = c.parentElement; while (sc && sc !== card && !/auto|scroll/.test(getComputedStyle(sc).overflowY)) sc = sc.parentElement;
    if (sc && sc !== card) { const sr = sc.getBoundingClientRect(), cy = cr.top + cr.height / 2; if (cy < sr.top || cy > sr.bottom) return; }
    if (c.matches('button, [role="slider"]')) {
      const h = document.elementFromPoint(cr.left + cr.width / 2, cr.top + cr.height / 2);
      if (!h || !(h === c || c.contains(h))) misses.push(`"${(c.textContent || c.getAttribute('aria-label') || '').trim().slice(0, 24)}" under ${h ? (h.id || String(h.className).split(' ')[0] || h.tagName) : 'null'}`);
    }
    if (c.textContent.trim() && c.scrollWidth > c.clientWidth + 2) clipped.push(`"${c.textContent.trim().slice(0, 24)}" ${c.scrollWidth}>${c.clientWidth}`);
  });
  const rail = document.getElementById('hbRail').getBoundingClientRect();
  return { open: true, l: r.left, t: r.top, r: r.right, b: r.bottom, iw: innerWidth, ih: innerHeight, railB: rail.bottom, misses, clipped };
};

const results = [];
try {
  for (const [w, h] of VIEWPORTS) {
    const vp = `${w}x${h}`;
    console.log(`\n=== ${vp} ===`);
    const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
    const { sessionId: s } = await send('Target.attachToTarget', { targetId, flatten: true });
    const errors = [];
    const onEv = (m) => {
      if (m.sessionId !== s) return;
      if (m.method === 'Runtime.exceptionThrown') errors.push('exception: ' + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
      if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push('console.error: ' + m.params.args.map((a) => a.value ?? a.description).join(' '));
      if (m.method === 'Log.entryAdded' && m.params.entry.level === 'error' && !/favicon/.test(m.params.entry.url || '')) errors.push('log: ' + m.params.entry.text);
    };
    listeners.push(onEv);
    await send('Runtime.enable', {}, s); await send('Log.enable', {}, s); await send('Page.enable', {}, s);
    await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 2, mobile: false }, s);
    await send('Page.navigate', { url: BASE }, s);
    await sleep(900);
    const ev = async (expr) => {
      const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }, s);
      if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      return r.result.value;
    };
    const shot = async (name, prefix = 'iter6') => {
      if (!SHOTS) return;
      const { data } = await send('Page.captureScreenshot', { format: 'png' }, s);
      const f = path.join(SHOTS, `hypnoboard_${prefix}_${vp}_${name}.png`);
      fs.writeFileSync(f, Buffer.from(data, 'base64'));
      console.log(`  Screenshot: ${f}`);
    };
    const mouse = (type, x, y, extra = {}) => send('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, ...extra }, s);
    const clickAt = async (sel) => {
      const r = await ev(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return null; e.scrollIntoView({ block: 'nearest' }); const b = e.getBoundingClientRect(); return { x: b.left + b.width / 2, y: b.top + b.height / 2 }; })()`);
      if (!r) return false;
      await mouse('mouseMoved', r.x, r.y, { buttons: 0 }); await mouse('mousePressed', r.x, r.y, { clickCount: 1 }); await mouse('mouseReleased', r.x, r.y, { clickCount: 1 });
      return true;
    };
    const KEYS = { '/': ['Slash', 191], '[': ['BracketLeft', 219], ']': ['BracketRight', 221], Escape: ['Escape', 27], k: ['KeyK', 75] };
    const press = async (key, modifiers = 0) => {
      const [code, vk] = KEYS[key];
      const text = key.length === 1 && !modifiers ? key : undefined;
      await send('Input.dispatchKeyEvent', { type: text ? 'keyDown' : 'rawKeyDown', key, code, windowsVirtualKeyCode: vk, modifiers, ...(text ? { text } : {}) }, s);
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: vk, modifiers }, s);
    };

    /* 1. Default board (factory preset 0) */
    let g = await ev(`(${PROBE})()`);
    check(`${vp} default: rail fits`, g.rail.sw <= g.rail.cw + 1 && !g.rail.out.length, `rail ${g.rail.sw}/${g.rail.cw} name="${g.rail.name}" ${g.rail.out.join('; ')}`);
    check(`${vp} default: 0 clipped text`, !g.clipped.length, g.clipped.slice(0, 6).join('; '));
    check(`${vp} default: 0 overlaps`, !g.overlaps.length, g.overlaps.slice(0, 6).join('; '));

    /* 2. Showcase board with all eight new blocks */
    await ev(SHOWCASE);
    await sleep(450);
    g = await ev(`(${PROBE})()`);
    const st = await ev('HypnoBoard.getState()');
    const models = st.rows.flat().map((id) => st.slots[id].model);
    check(`${vp} showcase: all 8 new blocks on the board`, NEW_IDS.every((m) => models.includes(m)), models.join(','));
    check(`${vp} showcase: rail fits`, g.rail.sw <= g.rail.cw + 1 && !g.rail.out.length, `rail ${g.rail.sw}/${g.rail.cw} ${g.rail.out.join('; ')}`);
    check(`${vp} showcase: 0 clipped text`, !g.clipped.length, g.clipped.slice(0, 8).join('; '));
    check(`${vp} showcase: 0 overlaps`, !g.overlaps.length, g.overlaps.slice(0, 8).join('; '));
    check(`${vp} showcase: controls hit-testable`, !g.hits.length, g.hits.slice(0, 6).join('; '));
    check(`${vp} showcase: no page overflow`, g.page.sw <= g.page.iw && g.page.sh <= g.page.ih, JSON.stringify(g.page));
    check(`${vp} showcase: no collapsed SVGs`, !g.svg0.length, g.svg0.slice(0, 5).join('; '));
    await sleep(2600);
    await shot('new_blocks_board');

    /* 2b. Iteration 4 face controls */
    const f4 = await ev(`(async () => { const H = HypnoBoard, wait = (ms) => new Promise((r) => setTimeout(r, ms)), q = (s) => document.querySelector(s);
      const st = () => H.getState(), slotOf = (m) => st().rows.flat().find((id) => st().slots[id].model === m);
      const dim = q('.hb-pedal[data-pedal="dim_rack"]'); dim.querySelector('.hb-dimbtn[data-mode="2"]').click(); await wait(30);
      const dimEng = st().slots[slotOf('dim_rack')].engine, dimSel = [...dim.querySelectorAll('.hb-dimbtn.is-sel')].map((b) => b.dataset.mode).join(),
        dimPressed = dim.querySelector('.hb-dimbtn[data-mode="2"]').getAttribute('aria-pressed');
      const ep = q('.hb-pedal[data-pedal="ep_preamp"]'); const e0 = st().slots[slotOf('ep_preamp')].engine, alt0 = ep.classList.contains('is-alt');
      ep.querySelector('.hb-tgl-sw').click(); await wait(30); const e1 = st().slots[slotOf('ep_preamp')].engine, alt1 = ep.classList.contains('is-alt');
      const sb = slotOf('bass_di'); H.setKnob(sb, 0, 0); await wait(20); const lit0 = q('.hb-pedal[data-pedal="bass_di"]').querySelectorAll('.hb-ledbar-segs i.on').length;
      H.setKnob(sb, 0, 1); await wait(20); const lit1 = q('.hb-pedal[data-pedal="bass_di"]').querySelectorAll('.hb-ledbar-segs i.on').length;
      H.setKnob(sb, 0, 0.5); await wait(20); const litH = q('.hb-pedal[data-pedal="bass_di"]').querySelectorAll('.hb-ledbar-segs i.on').length;
      const mg = q('.hb-pedal[data-pedal="micro_gran"]'), mm0 = mg.querySelector('.hb-matrix-mode').textContent;
      H.setEngine(slotOf('micro_gran'), 1);
      await wait(30); const mm1 = mg.querySelector('.hb-matrix-mode').textContent;
      const picto = q('.hb-pedal[data-pedal="orange_rock"]').querySelectorAll('.hb-klabel-picto svg').length;
      return { dimEng, dimSel, dimPressed, e0, e1, alt0, alt1, lit0, lit1, litH, mm0, mm1, picto }; })()`);
    check(`${vp} Dimension mode buttons select engine`, f4.dimEng === 2 && f4.dimSel === '2' && f4.dimPressed === 'true', JSON.stringify(f4));
    check(`${vp} EP toggle flips engine + bat`, f4.e1 !== f4.e0 && f4.alt1 !== f4.alt0, JSON.stringify({ e0: f4.e0, e1: f4.e1, alt0: f4.alt0, alt1: f4.alt1 }));
    check(`${vp} SansBass LED bar follows Drive`, f4.lit0 === 0 && f4.lit1 === 12 && f4.litH === 6, `${f4.lit0}/${f4.litH}/${f4.lit1}`);
    check(`${vp} Microcosm matrix shows the engine`, f4.mm0 && f4.mm1 && f4.mm0 !== f4.mm1, `${f4.mm0} -> ${f4.mm1}`);
    check(`${vp} Tangerine pictogram labels`, f4.picto === 5, String(f4.picto));
    g = await ev(`(${PROBE})()`);
    check(`${vp} after face clicks: 0 clipped, 0 overlaps`, !g.clipped.length && !g.overlaps.length, [...g.clipped, ...g.overlaps].slice(0, 6).join('; '));

    /* 2b5. Iteration 5: eight new enclosures on one board + their face parts */
    await ev(SHOWCASE5);
    await sleep(450);
    g = await ev(`(${PROBE})()`);
    const st5 = await ev('HypnoBoard.getState()');
    const models5 = st5.rows.flat().map((id) => st5.slots[id].model);
    check(`${vp} iter5: all 8 new blocks on the board`, NEW5.every((m) => models5.includes(m)), models5.join(','));
    check(`${vp} iter5: rail fits`, g.rail.sw <= g.rail.cw + 1 && !g.rail.out.length, `rail ${g.rail.sw}/${g.rail.cw} ${g.rail.out.join('; ')}`);
    check(`${vp} iter5: 0 clipped text`, !g.clipped.length, g.clipped.slice(0, 8).join('; '));
    check(`${vp} iter5: 0 overlaps`, !g.overlaps.length, g.overlaps.slice(0, 8).join('; '));
    check(`${vp} iter5: controls hit-testable`, !g.hits.length, g.hits.slice(0, 6).join('; '));
    check(`${vp} iter5: no page overflow, no collapsed SVGs`, g.page.sw <= g.page.iw && g.page.sh <= g.page.ih && !g.svg0.length, JSON.stringify(g.page) + ' ' + g.svg0.slice(0, 4).join('; '));
    await ev(`document.getElementById('hbToast').classList.remove('is-show')`);
    await sleep(1800);
    await shot('new_blocks_iter5');
    const f5 = await ev(`(async () => { const H = HypnoBoard, wait = (ms) => new Promise((r) => setTimeout(r, ms)), q = (s) => document.querySelector(s);
      const st = () => H.getState(), slotOf = (m) => st().rows.flat().find((id) => st().slots[id].model === m), pd = (m) => q('.hb-pedal[data-pedal="' + m + '"]');
      pd('synth_9').querySelector('.hb-wave[data-mode="2"]').click(); await wait(30);
      const synEng = st().slots[slotOf('synth_9')].engine, synSel = [...pd('synth_9').querySelectorAll('.hb-wave.is-sel')].map((b) => b.dataset.mode).join();
      const sp = pd('space_echo'), sp0 = st().slots[slotOf('space_echo')].engine, rot0 = sp.querySelector('.dl-rot').getAttribute('transform'), txt0 = sp.querySelector('.hb-dial-mode').textContent;
      sp.querySelector('.hb-dial-btn').click(); await wait(30);
      const sp1 = st().slots[slotOf('space_echo')].engine, rot1 = sp.querySelector('.dl-rot').getAttribute('transform'), txt1 = sp.querySelector('.hb-dial-mode').textContent;
      const bg = slotOf('bus_glue'), bm = HB.PEDAL_BY_ID.bus_glue, bLo = bm.vuInvert ? 1 : 0;
      H.setKnob(bg, bm.glow | 0, bLo); await wait(20); const vu0 = pd('bus_glue').style.getPropertyValue('--vu');
      H.setKnob(bg, bm.glow | 0, 1 - bLo); await wait(20); const vu1 = pd('bus_glue').style.getPropertyValue('--vu');
      const dialTexts = HB.PEDAL_BY_ID.space_echo.engines.map(HB.dialText);
      const td = slotOf('tube_driver'); H.setKnob(td, 0, 0.1); await wait(20); const gl0 = +pd('tube_driver').style.getPropertyValue('--glow');
      H.setKnob(td, 0, 0.9); await wait(20); const gl1 = +pd('tube_driver').style.getPropertyValue('--glow');
      const rt = slotOf('ring_thing'), rki = HB.PEDAL_BY_ID.ring_thing.pulse.ki; H.setKnob(rt, rki, 0); await wait(20); const p0 = parseFloat(pd('ring_thing').style.getPropertyValue('--pulse'));
      H.setKnob(rt, rki, 1); await wait(20); const p1 = parseFloat(pd('ring_thing').style.getPropertyValue('--pulse'));
      const ledAnim = getComputedStyle(pd('ring_thing').querySelector('.hb-led')).animationName;
      const jewels = ['soldano_100', 'hiwatt_100'].map((m) => !!pd(m).querySelector('.hb-amp-panel .hb-jewel')).every(Boolean);
      return { synEng, synSel, sp0, sp1, rot0, rot1, txt0, txt1, vu0, vu1, dialTexts, gl0, gl1, p0, p1, ledAnim, jewels }; })()`);
    check(`${vp} Synth-9 waveform buttons pick the engine`, f5.synEng === 2 && f5.synSel === '2', JSON.stringify({ e: f5.synEng, sel: f5.synSel }));
    check(`${vp} Space Echo mode dial steps + turns`, f5.sp1 !== f5.sp0 && f5.rot1 !== f5.rot0 && f5.txt0 && f5.txt1 && f5.txt0 !== f5.txt1, JSON.stringify({ e: [f5.sp0, f5.sp1], rot: [f5.rot0, f5.rot1], txt: [f5.txt0, f5.txt1] }));
    check(`${vp} Space Echo dial names are short and distinct`, f5.dialTexts.every((t) => t.length <= 9 && t !== '--') && new Set(f5.dialTexts).size === f5.dialTexts.length, f5.dialTexts.join(' | '));
    check(`${vp} Bus Glue GR needle follows the squeeze`, parseFloat(f5.vu0) > 40 && parseFloat(f5.vu1) < -30, `${f5.vu0} -> ${f5.vu1}`);
    check(`${vp} Butler tube glow follows Drive`, Math.abs(f5.gl0 - 0.1) < 1e-3 && Math.abs(f5.gl1 - 0.9) < 1e-3, `${f5.gl0} -> ${f5.gl1}`);
    check(`${vp} Ring Thing carrier LED pulses at the Rate`, f5.p1 < f5.p0 && f5.ledAnim === 'hbPulseLed', `${f5.p0}s -> ${f5.p1}s anim ${f5.ledAnim}`);
    check(`${vp} SLO-100 + Hi-Wattage jewel lamps`, f5.jewels);
    g = await ev(`(${PROBE})()`);
    check(`${vp} iter5 after face clicks: 0 clipped, 0 overlaps`, !g.clipped.length && !g.overlaps.length, [...g.clipped, ...g.overlaps].slice(0, 6).join('; '));

    /* 2b6. Iteration 6: ten new enclosures over two boards + their face parts */
    const m6 = [];
    for (const [tag, sc] of [['a', SHOWCASE6], ['b', SHOWCASE6B]]) {
      await ev(sc); await sleep(450);
      g = await ev(`(${PROBE})()`);
      const st6 = await ev('HypnoBoard.getState()');
      st6.rows.flat().forEach((id) => m6.push(st6.slots[id].model));
      check(`${vp} iter6${tag}: rail fits`, g.rail.sw <= g.rail.cw + 1 && !g.rail.out.length, `rail ${g.rail.sw}/${g.rail.cw} ${g.rail.out.join('; ')}`);
      check(`${vp} iter6${tag}: 0 clipped text`, !g.clipped.length, g.clipped.slice(0, 8).join('; '));
      check(`${vp} iter6${tag}: 0 overlaps`, !g.overlaps.length, g.overlaps.slice(0, 8).join('; '));
      check(`${vp} iter6${tag}: controls hit-testable`, !g.hits.length, g.hits.slice(0, 6).join('; '));
      check(`${vp} iter6${tag}: no page overflow, no collapsed SVGs`, g.page.sw <= g.page.iw && g.page.sh <= g.page.ih && !g.svg0.length, JSON.stringify(g.page) + ' ' + g.svg0.slice(0, 4).join('; '));
      if (tag === 'a') { await ev(`document.getElementById('hbToast').classList.remove('is-show')`); await sleep(1800); await shot('new_blocks_iter6'); }
    }
    check(`${vp} iter6: all 10 new blocks shown`, NEW6.every((m) => m6.includes(m)), [...new Set(m6)].join(','));
    const f6 = await ev(`(async () => { const H = HypnoBoard, wait = (ms) => new Promise((r) => setTimeout(r, ms)), q = (s) => document.querySelector(s);
      const st = () => H.getState(), slotOf = (m) => st().rows.flat().find((id) => st().slots[id].model === m), pd = (m) => q('.hb-pedal[data-pedal="' + m + '"]');
      const kt = pd('king_tone'), kId = slotOf('king_tone'), k0 = st().slots[kId].engine, a0 = kt.classList.contains('is-alt');
      kt.querySelector('.hb-fs[data-action="engine_next"]').click(); await wait(40);
      const k1 = st().slots[kId].engine, a1 = kt.classList.contains('is-alt'), kPress = kt.querySelector('.hb-fs[data-action="engine_next"]').getAttribute('aria-pressed');
      const bstLit = getComputedStyle(kt.querySelector('.dl-bst i')).boxShadow;
      const hp = pd('harm_perc'), h0 = st().slots[slotOf('harm_perc')].engine; hp.querySelector('.hb-tgl-sw').click(); await wait(30); const h1 = st().slots[slotOf('harm_perc')].engine;
      const sw = pd('seek_wah'), steps = sw.querySelectorAll('.hb-steps-row i').length, stepAnim = getComputedStyle(sw.querySelector('.hb-steps-row i')).animationName;
      const ski = HB.PEDAL_BY_ID.seek_wah.rate.ki, sId = slotOf('seek_wah'); H.setKnob(sId, ski, 0); await wait(20); const r0 = parseFloat(sw.style.getPropertyValue('--rate'));
      H.setKnob(sId, ski, 1); await wait(20); const r1 = parseFloat(sw.style.getPropertyValue('--rate'));
      const fz = pd('freeze_pad'), fzb = fz.querySelector('.hb-fs[data-action="infinite"]'); fzb.click(); await wait(30);
      const inf1 = fz.classList.contains('is-inf'), frostAnim = getComputedStyle(fz.querySelector('.hb-frost-win')).animationName; fzb.click(); await wait(30); const inf2 = fz.classList.contains('is-inf');
      const vbAnim = getComputedStyle(pd('vb20_vib').querySelector('.hb-led')).animationName;
      const treadles = ['slow_gear', 'vb20_vib'].every((m) => !!pd(m).querySelector('.fs-boss'));
      const cones = pd('cab_studio').querySelectorAll('.hb-cone').length, badge0 = pd('cab_studio').querySelector('.hb-ir-name').textContent;
      return { k0, k1, a0, a1, kPress, bstLit, h0, h1, steps, stepAnim, r0, r1, inf1, inf2, frostAnim, vbAnim, treadles, cones, badge0 }; })()`);
    check(`${vp} King of Tone BOOST stomp flips side + LED`, f6.k1 !== f6.k0 && f6.a1 !== f6.a0 && f6.kPress === String(f6.a1) && (!f6.a1 || f6.bstLit !== 'none'), JSON.stringify({ e: [f6.k0, f6.k1], alt: [f6.a0, f6.a1], pressed: f6.kPress, led: f6.bstLit.slice(0, 30) }));
    check(`${vp} Harmonic Percolator toggle flips the voicing`, f6.h1 !== f6.h0, `${f6.h0} -> ${f6.h1}`);
    check(`${vp} Seek-Wah 8 step LEDs run at the Rate`, f6.steps === 8 && f6.stepAnim === 'hbStep' && f6.r1 < f6.r0, JSON.stringify({ n: f6.steps, anim: f6.stepAnim, r: [f6.r0, f6.r1] }));
    check(`${vp} SuperEgo FREEZE holds + glows, second press releases`, f6.inf1 && !f6.inf2 && f6.frostAnim === 'hbFrost', JSON.stringify({ on: f6.inf1, off: f6.inf2, anim: f6.frostAnim }));
    check(`${vp} VB-20 LED pulses, BOSS treadles on Slow Gear + VB-20`, f6.vbAnim === 'hbPulseLed' && f6.treadles, `${f6.vbAnim} ${f6.treadles}`);
    check(`${vp} Cab Studio twin cones + built-in IR badge`, f6.cones === 2 && /BUILT-IN/.test(f6.badge0), `${f6.cones} cones "${f6.badge0}"`);
    const cabId = await ev(`HypnoBoard.getState().rows.flat().find((id) => HypnoBoard.getState().slots[id].model === 'cab_studio')`);
    await ev(`HypnoBoard.openModShop(${cabId})`); await sleep(250);
    let c6 = await ev(`(${CARD_PROBE})('#hbModShop')`);
    const cabLoad = await ev(`(async () => { const b = document.querySelector('#hbModShop [data-pick="ir"]'); const t = b && b.textContent.trim(); if (b) b.click();
      await new Promise((r) => setTimeout(r, 60)); const m = HypnoBoard.bridgeLog().filter((x) => x.type === 'pickFile').slice(-1)[0]; return { t, m }; })()`);
    check(`${vp} Cab Studio Mod-Shop: Load .wav sends pickFile ir`, cabLoad.t && /\.wav/i.test(cabLoad.t) && cabLoad.m && cabLoad.m.kind === 'ir' && cabLoad.m.slot === cabId, JSON.stringify(cabLoad));
    check(`${vp} Cab Studio Mod-Shop inside viewport, hit-testable, 0 clipped`, c6.open && c6.l >= 0 && c6.t >= 0 && c6.r <= c6.iw && c6.b <= c6.ih && !c6.misses.length && !c6.clipped.length, JSON.stringify({ l: c6.l, t: c6.t, r: c6.r, b: c6.b, m: c6.misses, c: c6.clipped }));
    await ev('HypnoBoard.closeModShop()'); await sleep(120);
    await ev(`window.__hbFileLoaded({ slot: ${cabId}, kind: 'ir', ok: true, path: '/irs/Oversized_4x12_Dynamic_Ribbon_Blend.wav' })`); await sleep(60);
    const cabB = await ev(`(() => { const b = document.querySelector('.hb-pedal[data-pedal="cab_studio"] .hb-ir-badge'); return { loaded: b.classList.contains('is-loaded'), name: b.querySelector('.hb-ir-name').textContent, title: b.title }; })()`);
    g = await ev(`(${PROBE})()`);
    check(`${vp} Cab Studio badge shows the loaded IR, 0 clipped`, cabB.loaded && /MESA/i.test(cabB.name) && !g.clipped.length && !g.overlaps.length, JSON.stringify(cabB) + ' ' + [...g.clipped, ...g.overlaps].slice(0, 4).join('; '));
    await ev(`document.getElementById('hbToast').classList.remove('is-show')`); await sleep(1800);
    await shot('new_blocks_iter6b');

    /* 2b7. Iteration 7: eight boutique enclosures + tape head, damper, channel LEDs, expression pedal */
    await ev(SHOWCASE7); await sleep(450);
    g = await ev(`(${PROBE})()`);
    const st7 = await ev('HypnoBoard.getState()');
    const models7 = st7.rows.flat().map((id) => st7.slots[id].model);
    check(`${vp} iter7: all 8 new blocks on the board`, NEW7.every((m) => models7.includes(m)), models7.join(','));
    check(`${vp} iter7: rail fits`, g.rail.sw <= g.rail.cw + 1 && !g.rail.out.length, `rail ${g.rail.sw}/${g.rail.cw} ${g.rail.out.join('; ')}`);
    check(`${vp} iter7: 0 clipped text`, !g.clipped.length, g.clipped.slice(0, 8).join('; '));
    check(`${vp} iter7: 0 overlaps`, !g.overlaps.length, g.overlaps.slice(0, 8).join('; '));
    check(`${vp} iter7: controls hit-testable`, !g.hits.length, g.hits.slice(0, 6).join('; '));
    check(`${vp} iter7: no page overflow, no collapsed SVGs`, g.page.sw <= g.page.iw && g.page.sh <= g.page.ih && !g.svg0.length, JSON.stringify(g.page) + ' ' + g.svg0.slice(0, 4).join('; '));
    const f7 = await ev(`(async () => { const H = HypnoBoard, wait = (ms) => new Promise((r) => setTimeout(r, ms)), q = (s) => document.querySelector(s);
      const st = () => H.getState(), slotOf = (m) => st().rows.flat().find((id) => st().slots[id].model === m), pd = (m) => q('.hb-pedal[data-pedal="' + m + '"]');
      const ep = slotOf('ep3_echo'); H.setKnob(ep, 0, 0.12); await wait(30); const s0 = pd('ep3_echo').style.getPropertyValue('--slide');
      H.setKnob(ep, 0, 0.88); await wait(30); const s1 = pd('ep3_echo').style.getPropertyValue('--slide');
      const pl = slotOf('plate_140'); H.setKnob(pl, 2, 0.18); await wait(20); const d0 = pd('plate_140').style.getPropertyValue('--slide');
      H.setKnob(pl, 2, 0.82); await wait(20); const d1 = pd('plate_140').style.getPropertyValue('--slide');
      const bg = slotOf('bogner_ub'); H.setEngine(bg, 0); await wait(20); const red = pd('bogner_ub').classList.contains('is-blue');
      H.setEngine(bg, 1); await wait(20); const blue = pd('bogner_ub').classList.contains('is-blue');
      const crest = ((pd('ampeg_b15').querySelector('.hb-amp-crest') || {}).textContent || '').trim();
      const parts = {
        enso: !!pd('zen_drive').querySelector('.hb-enso-svg'),
        tape: !!pd('ep3_echo').querySelector('.hb-tapehd-head'),
        damp: !!pd('plate_140').querySelector('.hb-damp-needle'),
        leds: pd('bogner_ub').querySelectorAll('.hb-chleds i').length,
        peak: !!pd('q_tron').querySelector('.hb-peak-led'),
        brown: pd('bassman_59').querySelectorAll('.ks-brownch').length,
        redk: pd('treble_boost').querySelectorAll('.ks-redchick').length,
      };
      return { s0, s1, d0, d1, red, blue, crest, parts }; })()`);
    check(`${vp} Echoplex tape head follows the Time knob`, parseFloat(f7.s0) < 0.2 && parseFloat(f7.s1) > 0.8 && f7.parts.tape, `${f7.s0} -> ${f7.s1}`);
    check(`${vp} Plate damper follows the Damping knob`, parseFloat(f7.d0) < 0.25 && parseFloat(f7.d1) > 0.75 && f7.parts.damp, `${f7.d0} -> ${f7.d1}`);
    check(`${vp} Uber-Gain channel LED flips with the engine`, f7.red === false && f7.blue === true && f7.parts.leds === 2, JSON.stringify({ red: f7.red, blue: f7.blue, leds: f7.parts.leds }));
    check(`${vp} Flip-Top crest, Zen circle, Q-Tron peak, Bassman + Rangemaster knobs`, f7.crest === 'B-15' && f7.parts.enso && f7.parts.peak && f7.parts.brown >= 5 && f7.parts.redk === 1, JSON.stringify(f7.parts) + ' crest=' + f7.crest);
    g = await ev(`(${PROBE})()`);
    check(`${vp} iter7 after face moves: 0 clipped, 0 overlaps`, !g.clipped.length && !g.overlaps.length, [...g.clipped, ...g.overlaps].slice(0, 6).join('; '));
    await ev(`document.getElementById('hbToast').classList.remove('is-show')`); await sleep(1600);
    await shot('new_blocks', 'iter7');
    const ex = await ev(`(async () => { const H = HypnoBoard, wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const clear = () => { H.closeModShop(); H.getState().rows.flat().forEach((id) => H.remove(id)); };
      clear(); H.add('bassman_59', 0); await wait(40);
      H.openModShop(H.getState().rows.flat()[0]); await wait(40);
      const ampHas = !!document.querySelector('#hbModShop [data-expr]');
      const shown = {};
      for (const m of ['cry_wah', 'pitch_wham', 'rotary_cab', 'slow_gear', 'q_tron']) {
        clear(); H.add(m, 0); await wait(30);
        H.openModShop(H.getState().rows.flat()[0]); await wait(40);
        const card = document.querySelector('#hbModShop');
        shown[m] = !!(card && card.querySelector('[data-expr]') && card.querySelector('[data-expr-release]') && /CC#11/.test(card.textContent));
      }
      clear(); H.add('cry_wah', 0); await wait(30);
      H.openModShop(H.getState().rows.flat()[0]); await wait(40);
      H.setExpression(0.37); await wait(30);
      const drag = H.bridgeLog().filter((m) => m.type === 'setGlobal' && m.key === 'expression').slice(-1)[0];
      const read1 = document.querySelector('#hbModShop .hb-expr-read').textContent;
      document.querySelector('#hbModShop [data-expr-release]').click(); await wait(30);
      const rel = H.bridgeLog().filter((m) => m.type === 'setGlobal' && m.key === 'expression').slice(-1)[0];
      const readRel = document.querySelector('#hbModShop .hb-expr-read').textContent;
      window.__hbTelemetry({ __mock: true, expr: 0.62, in: [0, 0], out: [0, 0], tuner: { note: 'E', cents: 0 } });
      const read2 = document.querySelector('#hbModShop .hb-expr-read').textContent;
      const live = document.querySelector('#hbModShop [data-expr-cc]').classList.contains('is-live');
      const api = H.expression();
      return { ampHas, shown, drag, read1, rel, readRel, read2, live, api }; })()`);
    let c7 = await ev(`(${CARD_PROBE})('#hbModShop')`);
    check(`${vp} expression slider only on expression blocks`, ex.ampHas === false && ['cry_wah', 'pitch_wham', 'rotary_cab', 'slow_gear', 'q_tron'].every((m) => ex.shown[m]), JSON.stringify({ ampHas: ex.ampHas, shown: ex.shown }));
    check(`${vp} expression drag sends setGlobal 0..1, Release sends -1`, ex.drag && Math.abs(ex.drag.value - 0.37) < 1e-3 && ex.read1 === '37%' && ex.rel && ex.rel.value === -1 && ex.readRel === 'REL', JSON.stringify({ drag: ex.drag, read1: ex.read1, rel: ex.rel, readRel: ex.readRel }));
    check(`${vp} telemetry.expr paints the CC#11 slider`, ex.read2 === '62%' && ex.live && ex.api && Math.abs(ex.api.value - 0.62) < 1e-3 && ex.api.midi === true, JSON.stringify({ read2: ex.read2, live: ex.live, api: ex.api }));
    check(`${vp} expression Mod-Shop inside viewport, hit-testable, 0 clipped`, c7.open && c7.l >= 0 && c7.t >= 0 && c7.r <= c7.iw && c7.b <= c7.ih && !c7.misses.length && !c7.clipped.length, JSON.stringify({ l: c7.l, t: c7.t, r: c7.r, b: c7.b, m: c7.misses, c: c7.clipped }));
    await ev('HypnoBoard.closeModShop()'); await sleep(80);
    await ev(SHOWCASE);
    await sleep(300);

    /* 2c. Deck finishes: every finish keeps the rail + board clean; choice survives a reload */
    const decks = await ev('HB.DECKS.map((d) => d.id)');
    check(`${vp} 4 deck finishes`, decks.join() === 'pedaltrain,tweed,walnut,carbon', decks.join());
    const deckFail = [], deckFinish = {};
    for (const d of decks) {
      await ev(`HypnoBoard.setDeck('${d}')`); await sleep(120);
      const gd = await ev(`(${PROBE})()`);
      const ds = await ev(`[document.getElementById('hbApp').dataset.deck, localStorage.getItem('hypnoboard.deck'), getComputedStyle(document.querySelector('.hb-deck')).backgroundImage.slice(0, 60)]`);
      if (ds[0] !== d || ds[1] !== d) deckFail.push(`${d}: dataset ${ds[0]} stored ${ds[1]}`);
      if (gd.rail.sw > gd.rail.cw + 1 || gd.overlaps.length || gd.clipped.length) deckFail.push(`${d}: rail ${gd.rail.sw}/${gd.rail.cw} ${[...gd.overlaps, ...gd.clipped].slice(0, 3).join('; ')}`);
      deckFinish[d] = ds[2];
    }
    check(`${vp} each deck finish applies + stays clean`, !deckFail.length, deckFail.slice(0, 4).join(' | '));
    check(`${vp} deck finishes look different`, new Set(Object.values(deckFinish)).size === decks.length, Object.values(deckFinish).join(' || ').slice(0, 200));
    await ev(`HypnoBoard.setDeck('walnut')`); await sleep(2200);
    await shot('deck_walnut');
    await ev(`HypnoBoard.setDeck('tweed')`);
    await send('Page.reload', {}, s); await sleep(1000);
    const kept = await ev(`[document.getElementById('hbApp').dataset.deck, document.querySelector('.hb-deckbtn[data-deck="tweed"]').getAttribute('aria-checked')]`);
    check(`${vp} deck finish survives reload`, kept[0] === 'tweed' && kept[1] === 'true', kept.join());
    await ev(SHOWCASE); await sleep(2400);
    await shot('deck_tweed');
    await ev(`HypnoBoard.setDeck('pedaltrain')`);

    /* 2c2. Patch cable styles: 4 swatches (real clicks), cables redrawn, saved across reloads */
    const cables = await ev('HB.CABLES.map((c) => c.id)');
    check(`${vp} 4 patch cable styles`, cables.join() === 'tweed,stage,neon,coiled', cables.join());
    await ev(`document.getElementById('hbPresetBtn').click()`); await sleep(200);
    const cabFail = [], cabLook = {};
    for (const cid of cables) {
      await clickAt(`#hbCableSw [data-cable="${cid}"]`); await sleep(120);
      const cs = await ev(`(() => { const svg = document.querySelector('#hbCables, .hb-cables'); const paths = svg ? [...svg.querySelectorAll('path')] : [];
        return { app: document.getElementById('hbApp').dataset.cable, stored: localStorage.getItem('hypnoboard.cable'), svg: svg && svg.dataset.style,
          checked: [...document.querySelectorAll('#hbCableSw [data-cable]')].filter((b) => b.getAttribute('aria-checked') === 'true').map((b) => b.dataset.cable),
          n: paths.length, bad: paths.filter((p) => !/^M[\\d.-]/.test(p.getAttribute('d') || '') || /NaN/.test(p.getAttribute('d'))).length,
          look: paths.map((p) => p.getAttribute('class') + ':' + getComputedStyle(p).stroke + ':' + getComputedStyle(p).strokeWidth).join('|'),
          name: document.getElementById('hbLooksName').textContent }; })()`);
      if (cs.app !== cid || cs.stored !== cid || cs.svg !== cid || cs.checked.join() !== cid) cabFail.push(`${cid}: ${JSON.stringify(cs).slice(0, 160)}`);
      if (!cs.n || cs.bad) cabFail.push(`${cid}: ${cs.n} paths, ${cs.bad} bad`);
      cabLook[cid] = cs.look;
    }
    check(`${vp} each cable style applies via its swatch`, !cabFail.length, cabFail.slice(0, 3).join(' | '));
    check(`${vp} cable styles look different`, new Set(Object.values(cabLook)).size === cables.length, Object.keys(cabLook).join());
    const looks = await ev(`(() => { const row = document.getElementById('hbPbLooks'), b = document.getElementById('hbPresetBrowser').getBoundingClientRect(), r = row.getBoundingClientRect();
      const kids = [...row.querySelectorAll('button, .hb-decksw-l, .hb-looks-name')].filter((e) => e.getBoundingClientRect().width > 0).map((e) => e.getBoundingClientRect());
      let ov = 0; for (let i = 0; i < kids.length; i++) for (let j = i + 1; j < kids.length; j++) { const a = kids[i], c = kids[j];
        if (Math.min(a.right, c.right) - Math.max(a.left, c.left) > 1 && Math.min(a.bottom, c.bottom) - Math.max(a.top, c.top) > 1) ov++; }
      return { over: row.scrollWidth > row.clientWidth + 1, inside: r.left >= b.left - 0.5 && r.right <= b.right + 0.5 && r.bottom <= b.bottom + 0.5, ov,
        decks: row.querySelectorAll('#hbDeckSw .hb-deckbtn').length, cables: row.querySelectorAll('#hbCableSw .hb-cablebtn').length }; })()`);
    check(`${vp} Looks row (deck + cables) fits, no overlaps`, !looks.over && looks.inside && !looks.ov && looks.decks === 4 && looks.cables === 4, JSON.stringify(looks));
    await ev(`document.getElementById('hbToast').classList.remove('is-show')`); await sleep(150);
    await shot('cable_styles');
    await ev(`document.getElementById('hbPbClose').click()`); await sleep(120);
    await ev(`HypnoBoard.setCable('neon')`);
    await send('Page.reload', {}, s); await sleep(1000);
    const ck = await ev(`[HypnoBoard.cable(), document.querySelector('#hbCableSw [data-cable="neon"]').getAttribute('aria-checked'), !!document.querySelector('.hb-cable-glow')]`);
    check(`${vp} cable style survives reload`, ck[0] === 'neon' && ck[1] === 'true' && ck[2], ck.join());
    await ev(SHOWCASE); await sleep(2200);
    await shot('cables_neon');
    await ev(`HypnoBoard.setCable('tweed')`);

    /* 2d. Preset Browser footer: User presets + JSON export / import */
    await ev(`localStorage.removeItem('hypnoboard.userPresets.v1')`);
    await ev(`document.getElementById('hbToast').classList.remove('is-show')`);
    await ev(`document.getElementById('hbPresetBtn').click()`); await sleep(250);
    let pc = await ev(`(${CARD_PROBE})('#hbPresetBrowser')`);
    const foot = await ev(`(() => { const f = document.getElementById('hbPbFoot'), b = document.getElementById('hbPresetBrowser').getBoundingClientRect(), r = f.getBoundingClientRect();
      const kids = [...f.querySelectorAll('button, label')].map((e) => e.getBoundingClientRect());
      return { over: f.scrollWidth > f.clientWidth + 1, inside: r.bottom <= b.bottom + 0.5 && r.left >= b.left - 0.5 && r.right <= b.right + 0.5,
        oneLine: kids.every((k) => Math.abs(k.top + k.height / 2 - (r.top + r.height / 2)) < 4), swatches: document.querySelectorAll('#hbDeckSw .hb-deckbtn').length }; })()`);
    check(`${vp} Preset Browser footer fits on one line`, pc.open && !foot.over && foot.inside && foot.oneLine && foot.swatches === 4, JSON.stringify(foot));
    check(`${vp} Preset Browser controls hit-testable, 0 clipped`, pc.open && !pc.misses.length && !pc.clipped.length, [...(pc.misses || []), ...(pc.clipped || [])].slice(0, 5).join('; '));
    check(`${vp} Preset Browser inside viewport`, pc.open && pc.l >= 0 && pc.t >= 0 && pc.r <= pc.iw && pc.b <= pc.ih, JSON.stringify(pc && { l: pc.l, t: pc.t, r: pc.r, b: pc.b }));
    const up = await ev(`(async () => { const H = HypnoBoard, wait = (ms) => new Promise((r) => setTimeout(r, ms)), q = (s) => document.querySelector(s);
      const sig = () => JSON.stringify(H.getState().rows.flat().map((id) => { const x = H.getState().slots[id]; return [x.model, x.engine, x.k.map((v) => +v.toFixed(3))]; }));
      const s0 = sig(); q('#hbUserName').value = 'Walnut Test Rig'; q('#hbUserSave').click(); await wait(80);
      const stored = JSON.parse(localStorage.getItem('hypnoboard.userPresets.v1') || '[]');
      const tab = q('#hbPbTabs [data-tab="user"]'); if (tab) tab.click(); await wait(60);
      const listed = [...document.querySelectorAll('#hbPbList .hb-pb-item.is-user')].map((b) => b.title || b.textContent.trim());
      H.remove(H.getState().rows[0][0]); H.add('screamer_808', 0); await wait(40); const changed = sig() !== s0;
      const item = q('#hbPbList .hb-pb-item.is-user'); if (item) item.click(); await wait(120);
      const restored = sig() === s0, sent = H.bridgeLog().filter((m) => m.type === 'setBoardState').length;
      const json = H.exportBoard(); let parsed = null; try { parsed = JSON.parse(json); } catch (e) { /* keep null */ }
      H.remove(H.getState().rows[0][0]); await wait(40);
      const imp = H.importBoard(JSON.stringify(Object.assign({}, parsed, { name: 'Imported Rig' }))); await wait(120);
      const afterImp = sig() === s0, names = H.userPresets().map((p) => p.name);
      return { stored: stored.map((p) => p.name), listed, changed, restored, sent, fmt: parsed && parsed.format, nslots: parsed && parsed.slots.length, imp, afterImp, names }; })()`);
    check(`${vp} User preset save -> listed under User`, up.stored.includes('Walnut Test Rig') && up.listed.some((t) => /Walnut Test Rig/.test(t)), JSON.stringify({ stored: up.stored, listed: up.listed }));
    check(`${vp} User preset load restores the board`, up.changed && up.restored && up.sent >= 1, JSON.stringify({ changed: up.changed, restored: up.restored, sent: up.sent }));
    check(`${vp} board JSON export / import round-trips`, up.fmt === 'hypnoboard.board' && up.nslots === 12 && up.afterImp && up.names.includes('Imported Rig'), JSON.stringify({ fmt: up.fmt, n: up.nslots, imp: up.imp, after: up.afterImp, names: up.names }));
    await ev('HypnoBoard.openPresetBrowser()'); await sleep(150);
    await ev(`document.getElementById('hbPbImport').click()`); await sleep(120);
    pc = await ev(`(${CARD_PROBE})('#hbPresetBrowser')`);
    const jd = await ev(`(() => { const j = document.getElementById('hbPbJson'), b = document.getElementById('hbPresetBrowser').getBoundingClientRect(), r = j.getBoundingClientRect();
      return { open: !j.hidden, inside: r.bottom <= b.bottom + 0.5 && r.top >= b.top, listH: document.getElementById('hbPbList').getBoundingClientRect().height,
        expanded: document.getElementById('hbPbImport').getAttribute('aria-expanded') }; })()`);
    check(`${vp} JSON drawer opens inside the browser, list still visible`, jd.open && jd.inside && jd.listH >= 40 && jd.expanded === 'true', JSON.stringify(jd));
    check(`${vp} JSON drawer controls hit-testable, 0 clipped`, pc.open && !pc.misses.length && !pc.clipped.length, [...(pc.misses || []), ...(pc.clipped || [])].slice(0, 5).join('; '));
    await ev(`document.querySelector('#hbPbTabs [data-tab="user"]') && document.querySelector('#hbPbTabs [data-tab="user"]').click()`); await sleep(80);
    await shot('user_presets');
    const del = await ev(`(async () => { const wait = (ms) => new Promise((r) => setTimeout(r, ms)), n0 = HypnoBoard.userPresets().length;
      const b = document.querySelector('#hbPbList .hb-pb-del'); b.click(); await wait(40); const armed = document.querySelector('#hbPbList .hb-pb-del').classList.contains('is-armed'), n1 = HypnoBoard.userPresets().length;
      document.querySelector('#hbPbList .hb-pb-del').click(); await wait(60); return { n0, armed, n1, n2: HypnoBoard.userPresets().length }; })()`);
    check(`${vp} User preset delete needs two clicks`, del.armed && del.n1 === del.n0 && del.n2 === del.n0 - 1, JSON.stringify(del));
    await ev(`document.getElementById('hbPbClose').click()`); await sleep(150);
    await ev(`localStorage.removeItem('hypnoboard.userPresets.v1')`);

    /* 2d5. Preset Favorites: real clicks on the star, Favorites filter, kept across a reload */
    await ev(`localStorage.removeItem('hypnoboard.favorites.v1')`);
    await send('Page.reload', {}, s); await sleep(1000);
    await ev(`document.getElementById('hbPresetBtn').click()`); await sleep(200);
    const favT = await ev(`(() => { const it = document.querySelectorAll('#hbPbList .hb-pb-uwrap')[1]; return it ? it.querySelector('.hb-pb-item').title.split(' · ')[0] : null; })()`);
    await clickAt('#hbPbList .hb-pb-uwrap:nth-child(2) .hb-pb-star'); await sleep(100);
    const fav1 = await ev(`(() => { const w = [...document.querySelectorAll('#hbPbList .hb-pb-uwrap')].find((x) => x.querySelector('.hb-pb-item').title.split(' · ')[0] === ${JSON.stringify(favT)});
      return { pressed: w && w.querySelector('.hb-pb-star').getAttribute('aria-pressed'), stored: JSON.parse(localStorage.getItem('hypnoboard.favorites.v1') || '[]'),
        n: document.getElementById('hbPbFavN').textContent, open: !document.getElementById('hbPresetBrowser').hidden }; })()`);
    check(`${vp} star adds a preset to Favorites (saved)`, fav1.pressed === 'true' && fav1.stored.includes('f:' + favT) && fav1.n === '1' && fav1.open, JSON.stringify(fav1));
    await clickAt('#hbPbFav'); await sleep(100);
    const fav2 = await ev(`({ items: [...document.querySelectorAll('#hbPbList .hb-pb-item')].map((b) => b.title.split(' · ')[0]), pressed: document.getElementById('hbPbFav').getAttribute('aria-pressed') })`);
    check(`${vp} Favorites filter shows only favorites`, fav2.pressed === 'true' && fav2.items.length === 1 && fav2.items[0] === favT, JSON.stringify(fav2));
    pc = await ev(`(${CARD_PROBE})('#hbPresetBrowser')`);
    check(`${vp} Favorites view hit-testable, 0 clipped`, pc.open && !pc.misses.length && !pc.clipped.length, [...(pc.misses || []), ...(pc.clipped || [])].slice(0, 5).join('; '));
    await ev(`document.getElementById('hbToast').classList.remove('is-show')`); await sleep(120);
    await shot('preset_favorites');
    await clickAt('#hbPbFav'); await sleep(80);
    await send('Page.reload', {}, s); await sleep(1000);
    await ev(`document.getElementById('hbPresetBtn').click()`); await sleep(200);
    const fav3 = await ev(`({ favs: HypnoBoard.favorites(), lit: [...document.querySelectorAll('#hbPbList .hb-pb-star[aria-pressed="true"]')].length })`);
    check(`${vp} Favorites kept across reload`, fav3.favs.includes('f:' + favT) && fav3.lit === 1, JSON.stringify(fav3));
    await clickAt('#hbPbList .hb-pb-star[aria-pressed="true"]'); await sleep(80);
    check(`${vp} star again removes the favorite`, !(await ev('HypnoBoard.favorites()')).length);

    /* 2d6. Inspire Me: real click builds a cohesive 4-6 block rig; seeded rigs follow the recipe */
    const n0 = await ev(`HypnoBoard.bridgeLog().filter((m) => m.type === 'setBoardState').length`);
    await clickAt('#hbInspire'); await sleep(350);
    const ins = await ev(`(() => { const st = HypnoBoard.getState(), ms = st.rows.flat().map((id) => st.slots[id].model);
      return { ms, name: document.getElementById('hbPresetName').textContent, full: document.getElementById('hbPresetBtn').title, user: document.getElementById('hbUserName').value,
        sent: HypnoBoard.bridgeLog().filter((m) => m.type === 'setBoardState').length, pb: !document.getElementById('hbPresetBrowser').hidden }; })()`);
    const recipe = await ev(`(() => { const bad = []; let themes = new Set();
      for (let sd = 1; sd <= 60; sd++) { const r = HypnoBoard.inspireRig(sd), ch = r.slots.filter(Boolean), cats = ch.map((x) => HB.PEDAL_BY_ID[x.model].cat);
        themes.add(r.theme);
        const ai = cats.indexOf('amp'), last = HB.PEDAL_BY_ID[ch[ch.length - 1].model];
        if (ch.length < 4 || ch.length > 6) bad.push(sd + ': ' + ch.length + ' blocks');
        if (cats.filter((c) => c === 'amp').length !== 1) bad.push(sd + ': amps ' + cats.join());
        if (ai < 1 || !['drive', 'pitch'].includes(cats[ai - 1])) bad.push(sd + ': no drive before amp ' + cats.join());
        if (!['time', 'pitch'].includes(last.cat)) bad.push(sd + ': ends on ' + last.id);
        if (new Set(ch.map((x) => x.model)).size !== ch.length) bad.push(sd + ': duplicate');
        if (!(r.pickup >= 0 && r.pickup < HB.PICKUPS.length) || r.name.length > 40) bad.push(sd + ': pickup/name ' + r.pickup + ' ' + r.name);
        ch.forEach((x) => { if (x.k.some((v) => !(v >= 0 && v <= 1)) || x.engine >= HB.PEDAL_BY_ID[x.model].engines.length) bad.push(sd + ': range ' + x.model); }); }
      const a = JSON.stringify(HypnoBoard.inspireRig(7)), b = JSON.stringify(HypnoBoard.inspireRig(7));
      return { bad, themes: themes.size, same: a === b }; })()`);
    check(`${vp} Inspire Me loads a 4-6 block rig`, ins.ms.length >= 4 && ins.ms.length <= 6 && ins.sent > n0 && ins.user && ins.full === ins.user && ins.pb, JSON.stringify(ins));
    check(`${vp} Inspire Me recipe (60 seeds: drive > amp > ... > time, 1 amp, valid ranges, seeded repeatable)`, !recipe.bad.length && recipe.themes >= 5 && recipe.same, recipe.bad.slice(0, 4).join('; ') + ` themes=${recipe.themes}`);
    g = await ev(`(${PROBE})()`);
    check(`${vp} Inspire Me board: rail fits, 0 clipped, 0 overlaps`, g.rail.sw <= g.rail.cw + 1 && !g.clipped.filter((x) => !/hbPresetBrowser|hb-pb/.test(x)).length && !g.overlaps.length, [`rail ${g.rail.sw}/${g.rail.cw}`, ...g.clipped, ...g.overlaps].slice(0, 6).join('; '));
    await ev(`HypnoBoard.inspire(11)`); await sleep(200);
    await ev(`document.getElementById('hbToast').classList.remove('is-show')`); await sleep(1900);
    await shot('inspire_me');
    await ev(`document.getElementById('hbPbClose').click()`); await sleep(120);

    /* 2d7. Keyboard shortcuts (real key events) */
    await ev(`document.activeElement && document.activeElement.blur()`);
    await press('/'); await sleep(150);
    const k1 = await ev(`({ open: !document.getElementById('hbPresetBrowser').hidden, focus: document.activeElement && document.activeElement.id, val: document.getElementById('hbPresetSearch').value })`);
    check(`${vp} "/" opens Preset Browser + focuses search`, k1.open && k1.focus === 'hbPresetSearch' && !k1.val.includes('/'), JSON.stringify(k1));
    const pre = await ev(`HypnoBoard.getState().preset`);
    await press('['); await sleep(80);
    const k2 = await ev(`({ preset: HypnoBoard.getState().preset, val: document.getElementById('hbPresetSearch').value })`);
    check(`${vp} "[" while typing goes into the search box`, k2.preset === pre && k2.val === '[', JSON.stringify(k2));
    await ev(`(() => { const e = document.getElementById('hbPresetSearch'); e.value = ''; e.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await press('Escape'); await sleep(100);
    const k3 = await ev(`document.getElementById('hbPresetBrowser').hidden`);
    check(`${vp} Escape closes Preset Browser`, k3);
    await ev(`document.activeElement && document.activeElement.blur()`);
    for (const [mod, label] of [[4, 'Cmd+K'], [2, 'Ctrl+K']]) {
      await press('k', mod); await sleep(150);
      const kk = await ev(`({ open: !document.getElementById('hbPresetBrowser').hidden, focus: document.activeElement && document.activeElement.id })`);
      check(`${vp} ${label} opens Preset Browser search`, kk.open && kk.focus === 'hbPresetSearch', JSON.stringify(kk));
      await press('Escape'); await sleep(100);
      await ev(`document.activeElement && document.activeElement.blur()`);
    }
    await ev('HypnoBoard.loadPreset(1)'); await sleep(150);
    await press(']'); await sleep(150);
    const s1 = await ev(`[HypnoBoard.getState().preset, HypnoBoard.getState().presetName]`);
    await press('['); await sleep(150); await press('['); await sleep(150);
    const s2 = await ev(`HypnoBoard.getState().preset`);
    const np = await ev(`HB.BOARD_PRESETS.length`);
    check(`${vp} "]" / "[" step presets`, s1[0] === 2 && s2 === 0 && np > 2, JSON.stringify({ s1, s2, np }));
    g = await ev(`(${PROBE})()`);
    check(`${vp} after preset steps: rail fits`, g.rail.sw <= g.rail.cw + 1 && !g.rail.out.length, `rail ${g.rail.sw}/${g.rail.cw} name="${g.rail.name}"`);
    await ev('HypnoBoard.openVault(0)'); await sleep(300);
    await press('Escape'); await sleep(250);
    const kv = await ev(`document.getElementById('hbVault').classList.contains('is-open')`);
    await ev('HypnoBoard.openModShop(HypnoBoard.getState().rows.flat()[0])'); await sleep(200);
    await press('Escape'); await sleep(150);
    const km = await ev(`document.getElementById('hbModShop').hidden`);
    await ev(`document.getElementById('hbTuner').click()`); await sleep(200);
    await press('Escape'); await sleep(150);
    const kt = await ev(`document.getElementById('hbTunerPop').hidden`);
    check(`${vp} Escape closes Vault, Mod-Shop, tuner`, !kv && km && kt, JSON.stringify({ vaultOpen: kv, modHidden: km, tunerHidden: kt }));

    /* 2e. Bridge parity: __hbAssetResult and __hbFileLoaded both land on the slot */
    const br = await ev(`(async () => { const wait = (ms) => new Promise((r) => setTimeout(r, ms)), H = HypnoBoard;
      H.getState().rows.flat().forEach((id) => H.remove(id)); H.add('nam_rig', 0); await wait(60); const id = H.getState().rows[0][0];
      window.__hbAssetResult({ slot: id, kind: 'nam', ok: true, name: 'Bridge_Test_A.nam' }); await wait(40);
      window.__hbFileLoaded({ slot: id, kind: 'ir', ok: true, path: '/x/y/Bridge_Cab_B.wav' }); await wait(40);
      const f = H.getState().slots[id].files || {};
      const badge = [...document.querySelectorAll('.hb-pedal[data-pedal="nam_rig"] .hb-nam-file, .hb-pedal[data-pedal="nam_rig"] .hb-file-name')].map((e) => e.textContent).join('|');
      window.__hbAssetResult({ slot: id, kind: 'nam', cancelled: true, ok: false }); await wait(40);
      return { nam: f.nam, ir: f.ir, badge, keep: (H.getState().slots[id].files || {}).nam }; })()`);
    check(`${vp} __hbAssetResult + __hbFileLoaded set slot files`, /Bridge_Test_A/.test(br.nam || '') && /Bridge_Cab_B/.test(br.ir || '') && /BRIDGE_/i.test(br.badge) && /Bridge_Test_A/.test(br.keep || ''), JSON.stringify(br));

    /* 3. Every block renders: a full 2x6 board cycling through all ${N_BLOCKS} models */
    const all = await ev('HB.PEDALS.map((p) => p.id)');
    check(`${vp} catalog has ${N_BLOCKS} blocks`, all.length === N_BLOCKS, String(all.length));
    const fullFail = [];
    for (let i = 0; i < all.length; i += 12) {
      const chunk = all.slice(i, i + 12);
      const r = await ev(`(() => { const H = HypnoBoard; H.getState().rows.flat().forEach((id) => H.remove(id));
        const c = ${JSON.stringify(chunk)}; let row = 0, units = 0;
        c.forEach((m) => { const u = HB.PEDAL_BY_ID[m].units; if (H.getState().rows[0].length >= 6) row = 1; H.add(m, row); });
        return document.querySelectorAll('.hb-deck .hb-pedal').length; })()`);
      await sleep(350);
      const gg = await ev(`(${PROBE})()`);
      if (r !== chunk.length) fullFail.push(`chunk ${i}: ${r}/${chunk.length} rendered`);
      gg.clipped.forEach((x) => fullFail.push(x)); gg.overlaps.forEach((x) => fullFail.push(x)); gg.hits.forEach((x) => fullFail.push(x));
      if (gg.rail.sw > gg.rail.cw + 1) fullFail.push(`rail overflow ${gg.rail.sw}/${gg.rail.cw}`);
    }
    check(`${vp} all ${N_BLOCKS} blocks render clean on full boards`, !fullFail.length, fullFail.slice(0, 8).join('; '));

    /* 4. Vault shows every block */
    await ev('HypnoBoard.openVault(0)'); await sleep(400);
    const vault = await ev(`(() => { const ids = [...document.querySelectorAll('#hbVault .hb-pedal')].map((p) => p.dataset.pedal);
      const chips = [...document.querySelectorAll('#hbVaultCats .hb-chip')]; const head = document.querySelector('.hb-vault-head');
      return { ids, chipClip: chips.filter((c) => c.scrollWidth > c.clientWidth + 2).map((c) => c.textContent), headOver: head.scrollWidth > head.clientWidth + 1 }; })()`);
    check(`${vp} Vault lists all ${N_BLOCKS}`, all.every((m) => vault.ids.includes(m)), `${vault.ids.length} shown`);
    check(`${vp} Vault header fits`, !vault.chipClip.length && !vault.headOver, vault.chipClip.join(',') + (vault.headOver ? ' header overflows' : ''));
    await ev('HypnoBoard.closeVault()'); await sleep(250);

    /* 4b. Vault search: real click opens + focuses, typing filters, empty state, Enter adds the first match */
    await ev(`(() => { const H = HypnoBoard; H.getState().rows.flat().forEach((id) => H.remove(id)); ['king_tone','tweed_champ'].forEach((m) => H.add(m, 0)); })()`); await sleep(150);
    await clickAt('#hbVaultBtn'); await sleep(400);
    const vs0 = await ev(`({ open: document.getElementById('hbVault').classList.contains('is-open'), focus: document.activeElement && document.activeElement.id })`);
    await send('Input.insertText', { text: 'wah' }, s); await sleep(150);
    const vs1 = await ev(`(() => { const ids = [...document.querySelectorAll('#hbVault .hb-pedal')].map((p) => p.dataset.pedal);
      const inp = document.getElementById('hbVaultSearch'), ir = inp.getBoundingClientRect(), head = document.querySelector('.hb-vault-head');
      const hit = document.elementFromPoint(ir.left + ir.width / 2, ir.top + ir.height / 2);
      return { ids, val: inp.value, hit: hit === inp || inp.contains(hit) || (hit && hit.closest('.hb-vault-search') !== null), headOver: head.scrollWidth > head.clientWidth + 1,
        inView: ir.left >= 0 && ir.right <= innerWidth && ir.top >= 0 }; })()`);
    const wahs = await ev(`HB.PEDALS.filter((p) => /wah/i.test(p.name + ' ' + p.sub + ' ' + p.id)).map((p) => p.id)`);
    check(`${vp} Vault search: click opens + focuses search`, vs0.open && vs0.focus === 'hbVaultSearch', JSON.stringify(vs0));
    check(`${vp} Vault search filters by typed words`, vs1.val === 'wah' && vs1.ids.length > 0 && vs1.ids.length < N_BLOCKS && vs1.ids.includes('seek_wah') && wahs.every((m) => vs1.ids.includes(m)), `${vs1.ids.length}: ${vs1.ids.join(',')}`);
    check(`${vp} Vault search box fits the header, hit-testable`, vs1.hit && !vs1.headOver && vs1.inView, JSON.stringify(vs1));
    await shot('vault_search');
    const multi = await ev(`(() => { const H = HypnoBoard; return { both: H.setVaultQuery('tweed champ'), a: H.setVaultQuery('tweed'), b: H.setVaultQuery('champ') }; })()`);
    check(`${vp} Vault search matches every word`, multi.both.includes('tweed_champ') && multi.both.every((m) => multi.a.includes(m) && multi.b.includes(m)) && multi.both.length < multi.a.length, JSON.stringify(multi));
    await ev(`HypnoBoard.setVaultQuery('zzzz no such block')`); await sleep(80);
    const empty = await ev(`({ n: document.querySelectorAll('#hbVault .hb-pedal').length, msg: (document.querySelector('#hbVault .hb-vault-empty') || {}).textContent || '' })`);
    check(`${vp} Vault search empty state`, empty.n === 0 && empty.msg.length > 0, JSON.stringify(empty));
    await ev(`HypnoBoard.setVaultQuery('')`); await ev(`document.getElementById('hbVaultSearch').focus()`);
    await send('Input.insertText', { text: 'freeze' }, s); await sleep(120);
    const before = await ev(`document.querySelectorAll('.hb-deck .hb-pedal').length`);
    const first = await ev(`(document.querySelector('#hbVault .hb-pedal') || {}).dataset.pedal`);
    await send('Input.dispatchKeyEvent', { type: 'rawKeyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 }, s);
    await send('Input.dispatchKeyEvent', { type: 'char', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r' }, s);
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 }, s); await sleep(400);
    const after = await ev(`(() => { const st = HypnoBoard.getState(); return { n: document.querySelectorAll('.hb-deck .hb-pedal').length, ms: st.rows.flat().map((id) => st.slots[id].model) }; })()`);
    check(`${vp} Vault search Enter adds the first match`, !!first && after.n === before + 1 && after.ms.includes(first), JSON.stringify({ before, first, after }));
    await ev('HypnoBoard.closeVault()'); await sleep(250);
    const vs2 = await ev(`({ q: document.getElementById('hbVaultSearch').value, open: document.getElementById('hbVault').classList.contains('is-open') })`);
    check(`${vp} closing the Vault clears the search`, !vs2.open && vs2.q === '', JSON.stringify(vs2));

    /* 5. Showcase board again; NAM Mod-Shop */
    await ev(`(() => { const H = HypnoBoard; H.getState().rows.flat().forEach((id) => H.remove(id));
      ['nam_rig','fuzz_face','blues_driver','pitch_wham'].forEach((m) => H.add(m, 0));
      ['rotary_cab','spring_tank','uni_vibe','acoustic_sim'].forEach((m) => H.add(m, 1));
      H.setSlotFile(0, 'nam', 'Dumble_ODS_Rhythm_Capture_v2.nam'); H.setSlotFile(0, 'ir', 'OwnHammer_412_V30_SM57.wav'); })()`);
    await sleep(400);
    await ev('HypnoBoard.openModShop(0)'); await sleep(250);
    let c = await ev(`(${CARD_PROBE})('#hbModShop')`);
    check(`${vp} NAM Mod-Shop inside viewport`, c.open && c.l >= 0 && c.t >= 0 && c.r <= c.iw && c.b <= c.ih, JSON.stringify(c && { l: c.l, t: c.t, r: c.r, b: c.b }));
    check(`${vp} NAM Mod-Shop controls hit-testable`, c.open && !c.misses.length, c.misses.slice(0, 5).join('; '));
    check(`${vp} NAM Mod-Shop 0 clipped text`, c.open && !c.clipped.length, c.clipped.slice(0, 5).join('; '));
    const fl = await ev(`[...document.querySelectorAll('#hbModShop [data-pick]')].map((b) => b.textContent.trim()).concat([...document.querySelectorAll('#hbModShop .hb-file-name')].map((b) => b.textContent))`);
    check(`${vp} NAM loaders + filename badges`, fl.includes('Load .nam Model') && fl.includes('Load .wav Cab IR') && fl.some((t) => /Dumble/.test(t)) && fl.some((t) => /OwnHammer/.test(t)), fl.join(' | '));
    await ev(`document.querySelector('#hbModShop [data-pick="nam"]').click()`); await sleep(80);
    const log = await ev(`HypnoBoard.bridgeLog().filter((m) => m.type === 'pickFile').slice(-1)[0]`);
    check(`${vp} Load .nam sends pickFile`, log && log.kind === 'nam' && log.slot === 0, JSON.stringify(log));
    await ev(`document.getElementById('hbToast').classList.remove('is-show')`).catch(() => {});
    await sleep(100);
    await shot('nam_modshop');
    await ev('HypnoBoard.closeModShop()'); await sleep(150);

    /* 6. Tuner popover */
    await ev(`document.getElementById('hbTuner').click()`); await sleep(250);
    c = await ev(`(${CARD_PROBE})('#hbTunerPop')`);
    check(`${vp} tuner popover inside viewport, below the rail`, c.open && c.l >= 0 && c.r <= c.iw && c.t >= c.railB && c.b <= c.ih, JSON.stringify(c && { l: c.l, t: c.t, r: c.r, b: c.b }));
    check(`${vp} tuner popover 0 clipped / hit-testable`, c.open && !c.clipped.length && !c.misses.length, [...(c.clipped || []), ...(c.misses || [])].join('; '));
    await ev(`document.getElementById('hbTpMute').click()`); await sleep(60);
    const mute = await ev(`[HypnoBoard.bridgeLog().filter((m) => m.type === 'setGlobal' && m.key === 'tunerMute').slice(-1)[0], document.getElementById('hbTpMute').getAttribute('aria-pressed')]`);
    check(`${vp} tuner mute sends setGlobal tunerMute`, mute[0] && mute[0].value === true && mute[1] === 'true', JSON.stringify(mute));
    g = await ev(`(${PROBE})()`);
    check(`${vp} tuner open: rail still fits`, g.rail.sw <= g.rail.cw + 1, `${g.rail.sw}/${g.rail.cw}`);
    await shot('tuner');
    await ev(`document.getElementById('hbTpMute').click()`);
    await ev(`document.getElementById('hbTuner').click()`); await sleep(150);

    /* 7. Knob UX: shift-drag fine, value pill, double-click glide reset */
    const kb = await ev(`(() => { const k = document.querySelector('.hb-pedal[data-pedal="fuzz_face"] .hb-knob[data-ki="1"]'); const r = k.getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2, slot: +k.closest('.hb-pedal').dataset.slot }; })()`);
    const kval = () => ev(`HypnoBoard.getState().slots[${kb.slot}].k[1]`);
    await ev(`HypnoBoard.setKnob(${kb.slot}, 1, 0.5)`);
    await mouse('mouseMoved', kb.x, kb.y, { buttons: 0 });
    await mouse('mousePressed', kb.x, kb.y, { clickCount: 1 });
    for (let i = 1; i <= 4; i++) await mouse('mouseMoved', kb.x, kb.y - i * 8);
    const tipDrag = await ev(`(() => { const t = document.getElementById('hbTip'), k = document.querySelector('.hb-pedal[data-pedal="fuzz_face"] .hb-knob[data-ki="1"] svg');
      const a = t.getBoundingClientRect(), b = k.getBoundingClientRect();
      const ov = Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
      return { shown: !t.hidden, text: t.textContent, ov, inside: a.left >= 0 && a.top >= 0 && a.right <= innerWidth && a.bottom <= innerHeight, clip: t.scrollWidth > t.clientWidth + 2 }; })()`);
    await mouse('mouseReleased', kb.x, kb.y - 32);
    const coarse = (await kval()) - 0.5;
    check(`${vp} value pill shows while dragging, clear of the knob`, tipDrag.shown && !tipDrag.ov && tipDrag.inside && !tipDrag.clip && /FUZZ/i.test(tipDrag.text), JSON.stringify(tipDrag));
    const tipGone = await ev(`document.getElementById('hbTip').hidden`);
    check(`${vp} value pill hides on release`, tipGone);
    await ev(`HypnoBoard.setKnob(${kb.slot}, 1, 0.5)`);
    await mouse('mousePressed', kb.x, kb.y, { clickCount: 1, modifiers: 8 });
    for (let i = 1; i <= 4; i++) await mouse('mouseMoved', kb.x, kb.y - i * 8, { modifiers: 8 });
    const fineTip = await ev(`document.getElementById('hbTip').textContent`);
    await mouse('mouseReleased', kb.x, kb.y - 32, { modifiers: 8 });
    const fine = (await kval()) - 0.5;
    check(`${vp} Shift-drag is 4x finer`, Math.abs(coarse / fine - 4) < 0.05 && /FINE/.test(fineTip), `coarse ${coarse.toFixed(4)} fine ${fine.toFixed(4)} tip "${fineTip}"`);
    const def = await ev(`HB.PEDAL_BY_ID.fuzz_face.knobs[1].def`);
    await ev(`HypnoBoard.setKnob(${kb.slot}, 1, 0.05)`);
    await mouse('mousePressed', kb.x, kb.y, { clickCount: 1 }); await mouse('mouseReleased', kb.x, kb.y, { clickCount: 1 });
    await mouse('mousePressed', kb.x, kb.y, { clickCount: 2 }); await mouse('mouseReleased', kb.x, kb.y, { clickCount: 2 });
    await sleep(60);
    const mid1 = await kval();
    await sleep(400);
    const end1 = await kval();
    check(`${vp} double-click glides back to default`, Math.abs(end1 - def) < 1e-6 && mid1 !== 0.05, `mid ${mid1.toFixed(3)} end ${end1} def ${def}`);

    /* 8. A / B compare */
    const ab = await ev(`(async () => { const H = HypnoBoard, wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const sig = () => JSON.stringify((({ rows, slots }) => ({ rows, slots }))(H.getState()));
      const a0 = sig(); H.ab('B'); await wait(50);
      const bCopy = sig() === a0; H.remove(H.getState().rows[1][0]); H.add('screamer_808', 1); H.setKnob(H.getState().rows[0][1], 0, 0.11); await wait(50);
      const b1 = sig(); H.ab('A'); await wait(80); const backA = sig() === a0; H.ab('B'); await wait(80); const backB = sig() === b1;
      const sent = H.bridgeLog().filter((m) => m.type === 'setBoardState').length;
      return { bCopy, backA, backB, sent, cur: H.abState().cur }; })()`);
    check(`${vp} A/B compare restores each rig`, ab.bCopy && ab.backA && ab.backB && ab.cur === 'B' && ab.sent >= 2, JSON.stringify(ab));
    g = await ev(`(${PROBE})()`);
    check(`${vp} after A/B: 0 overlaps, rail fits`, !g.overlaps.length && g.rail.sw <= g.rail.cw + 1, g.overlaps.slice(0, 4).join('; '));
    await ev('HypnoBoard.ab("A")'); await sleep(200);

    /* 9. Face actions: rotor slow/fast, whammy interval, vibe mode */
    const fa = await ev(`(async () => { const wait = (ms) => new Promise((r) => setTimeout(r, ms)); const q = (s) => document.querySelector(s);
      const rot = q('.hb-pedal[data-pedal="rotary_cab"]'); rot.querySelector('[data-action="rotor"]').click(); await wait(30);
      const fast = rot.classList.contains('is-fast') && rot.querySelector('.hb-rotor-speed').textContent === 'FAST';
      const wh = q('.hb-pedal[data-pedal="pitch_wham"]'); const s0 = wh.querySelector('.hb-seg7-val').textContent;
      wh.querySelector('.hb-seg7').click(); await wait(30); const s1 = wh.querySelector('.hb-seg7-val').textContent;
      const uv = q('.hb-pedal[data-pedal="uni_vibe"]'); const m0 = uv.querySelector('.hb-lamp-mode').textContent;
      uv.querySelector('[data-action="engine_next"]').click(); await wait(30); const m1 = uv.querySelector('.hb-lamp-mode').textContent;
      return { fast, s0, s1, m0, m1 }; })()`);
    check(`${vp} face switches (rotor, interval, vibe mode)`, fa.fast && fa.s0 !== fa.s1 && fa.m0 !== fa.m1, JSON.stringify(fa));

    /* 10. Live activity glow: host telemetry above 0.02 lights jacks + engaged pedals; silence turns it off */
    const act = await ev(`(async () => { const H = HypnoBoard, raf = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      const st = H.getState(), ids = st.rows.flat(), byp = ids[1]; if (!st.slots[byp].bypass) H.toggleBypass ? H.toggleBypass(byp) : document.querySelector('.hb-pedal[data-slot="' + byp + '"] .hb-fs[data-action="bypass"]').click();
      const tel = (lv) => { const sl = []; for (let i = 0; i < 12; i++) sl.push({ level: ids.includes(i) && !H.getState().slots[i].bypass ? lv : 0, active: 1 }); window.__hbTelemetry({ in: [lv, lv], out: [lv, lv], slots: sl }); };
      tel(0.4); await raf(); const on = H.activity(), jackOn = document.querySelector('.hb-jackbay.is-live, .is-live .hb-jack-hole, [data-jack].is-live') !== null;
      const glow = getComputedStyle(document.querySelector('.hb-pedal.is-live'), '::before').opacity, bypLive = document.querySelector('.hb-pedal[data-slot="' + byp + '"]').classList.contains('is-live');
      tel(0); await raf(); const off = H.activity(), anyLive = document.querySelectorAll('.is-live').length;
      return { on, jackOn, glow, bypLive, bypassed: H.getState().slots[byp].bypass, off, anyLive, n: ids.length }; })()`);
    check(`${vp} activity glow: jacks + engaged pedals light above 0.02`, act.on.in && act.on.out && act.jackOn && act.on.slots.length === act.n - 1 && !act.bypLive && act.bypassed, JSON.stringify(act));
    check(`${vp} activity glow: silence turns it all off`, !act.off.in && !act.off.out && !act.off.slots.length && act.anyLive === 0, JSON.stringify(act.off) + ' live=' + act.anyLive);
    await sleep(1900); // let toasts clear before the final shot

    check(`${vp} 0 console errors`, !errors.length, errors.slice(0, 5).join('; '));
    await shot('final_board');
    listeners.splice(listeners.indexOf(onEv), 1);
    await send('Target.closeTarget', { targetId });
  }
  check('no missing UI files', !missing.length, missing.join(', '));
} catch (e) {
  failed++;
  console.log('  FAIL harness: ' + (e.stack || e.message));
} finally {
  try { ws.close(); } catch { /* ignore */ }
  proc.kill('SIGKILL');
  srv.close();
  try { fs.rmSync(prof, { recursive: true, force: true }); } catch { /* ignore */ }
}
console.log(`\nUI viewports: ${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
