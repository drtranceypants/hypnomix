#!/usr/bin/env node
/*
 * HypnoBoard — Real-Browser UI Geometry, Hit-Test & Visual Capture Gate (LOCKED).
 *
 * Zero npm deps: serves native/hypnoboard/ui/ over node:http, launches the real
 * /Applications/Google Chrome.app in --headless=new with a throwaway profile, and
 * drives it over the Chrome DevTools Protocol using Node's built-in WebSocket.
 *
 * Viewports: 1240x460 (half-screen bottom bar) and 1440x520.
 * Asserts per viewport:
 *   1. zero JS console errors / uncaught page exceptions / failed local requests
 *   2. zero clipped button / pill / chip text   (scrollWidth <= clientWidth + 2)
 *   3. zero collapsed 0x0 SVGs inside visible elements
 *   4. zero sibling overlaps between pedals, between knobs inside a pedal, and between buttons
 *   5. no page-level horizontal/vertical overflow beyond the viewport
 *   6. SVG patch cables present, every path has non-empty geometry
 *   7. drag-and-drop reorder (real mouse input via CDP) changes DOM order AND redraws cables
 *   8. right-click (real contextmenu via CDP) opens the Mod-Shop card fully inside the viewport,
 *      for the first, last-in-row-1 and last-in-row-2 pedals, and every visible control in the
 *      card passes document.elementFromPoint() hit-testing
 *   9. pedal knobs/buttons are hit-testable (elementFromPoint lands on the control or a child)
 *  Iteration 3 (added; the checks above are unchanged), all with real CDP mouse/keyboard input:
 *  10. #hbPickupSelect visible, inside the viewport, not clipped by an ancestor, hit-testable, selected
 *      voicing text fits; changing it updates state + sends setGlobal pickup; loading a preset updates it
 *  11. #hbPresetBrowser opens from #hbPresetBtn inside the viewport; every category tab is reachable,
 *      selects, and lists only its own presets (badge == list); search narrows ("bass") and empties
 *      on a nonsense query; Escape closes it (aria-expanded back to false)
 *  12. #hbVault "Amps & Cabs" tab lists exactly the amp blocks; adding one grows the board by one pedal
 *      with zero overlaps / clipped text / off-screen pedals / broken cables
 *  13. right-clicking that amp opens #hbModShop with 7 Speaker Cabinet pills fully inside the viewport
 *      and the card, default cab checked; clicking a pill switches the cab (setSlotParam subdiv)
 *  Iteration 4 (added; everything above is unchanged), real CDP mouse/keyboard input:
 *  14. A/B Rig Compare: A -> fresh B is an exact copy of A; a knob drag + power-footswitch click land in B;
 *      switching back to A restores the original rig exactly (key-sorted full state, knob face, footswitch,
 *      setBoardState sent); B keeps its edits; the final switch leaves A active and intact
 *  15. Chromatic tuner: clicking #hbTuner opens #hbTunerPop with the pop-up and every visible part inside the
 *      viewport; #hbTpMute is hit-testable and toggles on then off (aria-pressed, muted classes, exactly one
 *      setGlobal tunerMute per click, pop-up stays open); Escape closes it (aria-expanded false)
 *  16. Knob reset: a real 60 px drag moves a knob >= 0.3 off its default (paramBegin / setSlotParam / paramEnd,
 *      aria-valuenow follows); a real double-click glides it back to exactly its default
 *  Iteration 5 (added; everything above is unchanged), real CDP mouse/keyboard input + real page reloads:
 *  17. Deck Finish switcher (#hbDeckSw in the Preset Browser footer): exactly the 4 finishes (Vintage Tweed, Walnut
 *      Boutique, Stage Carbon, Dark Pedaltrain), all hit-testable; clicking each sets data-deck on #hbApp, checks only
 *      that button, saves it, and survives a reload with the same look; the 4 finishes look different
 *  18. User Presets: typing a name and pressing Save lists it (once) in the User tab and names the board; loading a
 *      factory preset then clicking the User preset restores the saved rig exactly (setBoardState sent); it survives a
 *      reload; the first bin click only arms delete, the second removes exactly that preset (list, badge, storage)
 *
 *  Iteration 6 (added; every earlier assertion is unchanged), real CDP mouse/keyboard input + a real page reload:
 *  19. Flake fix for check 13: before the right-click, the newly added amp must be hit-testable at the click point with a
 *      rect that holds still for 3 frames (settleEl), and the card gets up to 2 s to open. No limit changed.
 *  20. Preset Favorites: starring a factory preset sets aria-pressed, stores it (hypnoboard.favorites.v1) and adds 1 to
 *      the badge; the Favorites filter lists exactly the starred presets (count = badge); the star survives a reload;
 *      unstarring it in the Favorites view removes it from list, storage and badge; filter off restores the full list
 *  21. Inspire Me x3: each click loads a new serial board of 4-6 known, engaged blocks with exactly 1 amp, a valid
 *      pickup and the name put in the Save box (setBoardState sent); the DOM matches the state; 0 overlaps / clipped
 *      text / off-screen pedals, and every cable is present and attached
 *  Iteration 7 (added; every earlier assertion is unchanged), real CDP mouse/keyboard input + real page reloads:
 *  22. Vault search: open #hbVault, type 5150, the strip lists exactly the blocks whose name/subtitle/id/category/
 *      engines contain that word; clearing the box restores the full All list; type azure, Enter adds the first
 *      match; closing the Vault resets the search (empty on close and on the next open)
 *  23. Patch cable styles in #hbPresetBrowser (#hbCableSw): Tweed Braided, Stage Black, Neon Synth, Boutique Coiled.
 *      Each click sets #hbApp[data-cable], svg.hb-cables[data-style], the braid/glow/coil path classes, aria-checked
 *      and localStorage['hypnoboard.cable'], and the same look comes back after a reload
 *
 * Never loosen a limit here to make a UI change pass — fix the UI (see native/README.md).
 *
 * Usage: node native/hypnoboard/tests/test_hb_ui_geometry.mjs [--shots <dir>]
 * Prints `Screenshot: <abs_path> | <desc>` lines and a final `UI: N passed, M failed` summary.
 */
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const UI_DIR = process.env.HB_UI_DIR ? path.resolve(process.env.HB_UI_DIR) : path.resolve(HERE, '..', 'ui'); // override only for harness self-tests
const CHROME = process.env.HB_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const DEFAULT_SHOTS = path.join(os.tmpdir(), 'hb-ui-shots');
const argShots = process.argv.indexOf('--shots');
const SHOT_DIR = argShots > 0 ? path.resolve(process.argv[argShots + 1]) : (process.env.HB_SHOTS || DEFAULT_SHOTS);

const VIEWPORTS = [
  { name: '1240x460', w: 1240, h: 460 },
  { name: '1440x520', w: 1440, h: 520 },
];

/* Stable hooks agreed with ui-artisan (board #5 / #7). */
const SEL = {
  pedal: '.hb-pedal[data-slot]',
  cables: 'svg.hb-cables',
  modshop: '#hbModShop, .hb-modshop, [data-modshop]',
  pill: 'button, .pill, .hb-pill, .chip, .hb-chip, [role="button"], [class*="pill"], [class*="chip"]',
  knob: '.knob, .hb-knob, [data-knob], [role="slider"]',
};

let passed = 0, failed = 0;
const failures = [];
function check(name, ok, detail = '') {
  if (ok) { passed++; console.log(`  PASS ${name}${detail ? ' — ' + detail : ''}`); }
  else { failed++; failures.push(`${name}: ${detail}`); console.log(`  FAIL ${name} — ${detail}`); }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ---------------- static server ---------------- */
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.json': 'application/json',
  '.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf', '.wav': 'audio/wav' };
const missing = [];
function startServer() {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const u = decodeURIComponent(new URL(req.url, 'http://x').pathname);
      let p = path.normalize(path.join(UI_DIR, u === '/' ? 'index.html' : u));
      if (!p.startsWith(UI_DIR)) { res.writeHead(403); return res.end(); }
      fs.readFile(p, (err, data) => {
        if (err) {
          if (!u.endsWith('favicon.ico')) missing.push(u);
          res.writeHead(404); return res.end();
        }
        res.writeHead(200, { 'Content-Type': MIME[path.extname(p)] || 'application/octet-stream', 'Cache-Control': 'no-store' });
        res.end(data);
      });
    });
    srv.listen(0, '127.0.0.1', () => resolve(srv));
  });
}

/* ---------------- minimal CDP client ---------------- */
function launchChrome() {
  const prof = fs.mkdtempSync(path.join(os.tmpdir(), 'hb-ui-chrome-'));
  const proc = spawn(CHROME, [
    '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${prof}`,
    '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--hide-scrollbars',
    '--mute-audio', '--disable-background-networking', '--force-color-profile=srgb', 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  return new Promise((resolve, reject) => {
    let buf = '';
    const to = setTimeout(() => reject(new Error('Chrome did not expose DevTools within 20s')), 20000);
    proc.stderr.on('data', (d) => {
      buf += d.toString();
      const m = buf.match(/DevTools listening on (ws:\/\/\S+)/);
      if (m) { clearTimeout(to); resolve({ proc, ws: m[1], prof }); }
    });
    proc.on('exit', (c) => { clearTimeout(to); reject(new Error(`Chrome exited early (${c}): ${buf.slice(-400)}`)); });
  });
}

class CDP {
  constructor(url) { this.url = url; this.id = 0; this.pending = new Map(); this.listeners = []; }
  open() {
    return new Promise((resolve, reject) => {
      this.ws = new WebSocket(this.url);
      this.ws.onopen = () => resolve();
      this.ws.onerror = (e) => reject(e);
      this.ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.id && this.pending.has(msg.id)) {
          const { res, rej } = this.pending.get(msg.id); this.pending.delete(msg.id);
          msg.error ? rej(new Error(`${msg.error.message} ${msg.error.data || ''}`)) : res(msg.result);
        } else if (msg.method) {
          for (const l of this.listeners) l(msg);
        }
      };
    });
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    return new Promise((res, rej) => {
      // a hung DevTools call fails the run in 30 s (and the finally block closes Chrome) instead of running into the ratchet timeout
      const to = setTimeout(() => { if (this.pending.delete(id)) rej(new Error(`CDP ${method} timed out after 30 s`)); }, 30000);
      this.pending.set(id, { res: (v) => { clearTimeout(to); res(v); }, rej: (e) => { clearTimeout(to); rej(e); } });
      this.ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
    });
  }
  on(fn) { this.listeners.push(fn); }
  close() { try { this.ws.close(); } catch { /* ignore */ } }
}

/* ---------------- in-page geometry probes ---------------- */
const PAGE_PROBE = (SEL) => {
  const out = { clipped: [], svg0: [], overlaps: [], overflow: null, pedals: [], cables: null, knobHits: [] };
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return false;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    }
    return true;
  };
  const label = (el) => {
    const t = (el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40);
    return `${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}${el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).join('.') : ''} "${t}"`;
  };
  const inter = (a, b) => {
    const x = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    return x > 1 && y > 1 ? x * y : 0;
  };
  // 1. clipped text in buttons / pills (only elements carrying their own text)
  const seen = new Set();
  document.querySelectorAll(SEL.pill).forEach((el) => {
    if (seen.has(el) || !vis(el)) return; seen.add(el);
    if (!el.textContent.trim()) return;
    const cs = getComputedStyle(el);
    if (el.scrollWidth > el.clientWidth + 2 && cs.overflowX !== 'auto' && cs.overflowX !== 'scroll')
      out.clipped.push(`${label(el)} scrollW=${el.scrollWidth} clientW=${el.clientWidth}`);
    if (el.scrollHeight > el.clientHeight + 2 && cs.overflowY !== 'auto' && cs.overflowY !== 'scroll' && el.clientHeight > 0)
      out.clipped.push(`${label(el)} scrollH=${el.scrollHeight} clientH=${el.clientHeight}`);
  });
  // 2. collapsed SVGs
  document.querySelectorAll('svg').forEach((s) => {
    if (s.parentElement && !vis(s.parentElement)) return;
    const cs = getComputedStyle(s);
    if (cs.display === 'none' || cs.visibility === 'hidden') return;
    const r = s.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) out.svg0.push(`${label(s.parentElement || s)} svg ${r.width}x${r.height}`);
  });
  // 3. sibling overlaps
  const pairs = (els, kind) => {
    for (let i = 0; i < els.length; i++) for (let j = i + 1; j < els.length; j++) {
      const a = els[i], b = els[j];
      if (a.contains(b) || b.contains(a)) continue;
      const area = inter(a.getBoundingClientRect(), b.getBoundingClientRect());
      if (area > 0) out.overlaps.push(`${kind}: ${label(a)} x ${label(b)} (${Math.round(area)}px²)`);
    }
  };
  const pedals = [...document.querySelectorAll(SEL.pedal)].filter(vis);
  pairs(pedals, 'pedal');
  pedals.forEach((p) => pairs([...p.querySelectorAll(SEL.knob)].filter(vis), 'knob'));
  const modshopOpen = [...document.querySelectorAll(SEL.modshop)].some(vis);
  pairs([...document.querySelectorAll('button')].filter((b) => vis(b) && !(modshopOpen && b.closest(SEL.modshop))), 'button');
  // 4. page overflow
  const de = document.documentElement;
  out.overflow = { sw: de.scrollWidth, sh: de.scrollHeight, iw: innerWidth, ih: innerHeight };
  // 5. pedals + rows
  out.pedals = pedals.map((p) => { const r = p.getBoundingClientRect();
    return { slot: p.dataset.slot, pedal: p.dataset.pedal || p.dataset.type || '', x: r.left, y: r.top, w: r.width, h: r.height }; });
  // 6. cables
  const cab = [...document.querySelectorAll(SEL.cables)].filter(vis);
  const paths = cab.flatMap((s) => [...s.querySelectorAll('path.hb-cable')]);
  // signal order = row-major by data-row/data-index (serial flow)
  const order = [...pedals].sort((a, b) => (+a.dataset.row - +b.dataset.row) || (+a.dataset.index - +b.dataset.index));
  const expectPairs = [];
  for (let i = 0; i + 1 < order.length; i++) expectPairs.push(`${order[i].dataset.slot}>${order[i + 1].dataset.slot}`);
  const near = (pt, el, tol) => { const r = el.getBoundingClientRect();
    return pt.x >= r.left - tol && pt.x <= r.right + tol && pt.y >= r.top - tol && pt.y <= r.bottom + tol; };
  const endpointMiss = [];
  const pairs2 = paths.map((p) => {
    const f = p.dataset.from, t = p.dataset.to;
    try {
      const L = p.getTotalLength(); const m = p.getScreenCTM();
      const a = new DOMPoint(p.getPointAtLength(0).x, p.getPointAtLength(0).y).matrixTransform(m);
      const b = new DOMPoint(p.getPointAtLength(L).x, p.getPointAtLength(L).y).matrixTransform(m);
      const fe = document.querySelector(`${SEL.pedal}[data-slot="${f}"]`), te = document.querySelector(`${SEL.pedal}[data-slot="${t}"]`);
      if (fe && te && !((near(a, fe, 48) && near(b, te, 48)) || (near(b, fe, 48) && near(a, te, 48))))
        endpointMiss.push(`${f}>${t} ends (${Math.round(a.x)},${Math.round(a.y)})-(${Math.round(b.x)},${Math.round(b.y)})`);
    } catch (e) { endpointMiss.push(`${f}>${t} ${e.message}`); }
    return `${f}>${t}`;
  });
  const sigPairs = pairs2.filter((x) => !/undefined/.test(x));
  out.cables = {
    svgs: cab.length,
    paths: paths.length,
    nonEmpty: paths.filter((p) => { try { return (p.getTotalLength ? p.getTotalLength() : 0) > 4; } catch { return false; } }).length,
    sig: paths.map((p) => p.getAttribute('d')).join('|'),
    pairs: pairs2.join(','),
    missingFromTo: paths.length - sigPairs.length,
    missingPairs: expectPairs.filter((x) => !sigPairs.includes(x)),
    endpointMiss,
  };
  // 7. knob / button hit tests inside pedals
  pedals.forEach((p) => p.querySelectorAll(`${SEL.knob}, button`).forEach((k) => {
    if (!vis(k)) return;
    const r = k.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (cx < 0 || cy < 0 || cx > innerWidth || cy > innerHeight) { out.knobHits.push(`${label(k)} centre off-screen`); return; }
    const hit = document.elementFromPoint(cx, cy);
    if (!hit || !(k === hit || k.contains(hit) || hit.contains(k) && hit.closest(SEL.pedal) === p))
      out.knobHits.push(`${label(k)} covered by ${hit ? label(hit) : 'null'}`);
  }));
  return out;
};

const MODSHOP_PROBE = (SEL) => {
  const vis = (el) => { const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return false;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) { const cs = getComputedStyle(e);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false; } return true; };
  const card = [...document.querySelectorAll(SEL.modshop)].find(vis);
  if (!card) return { open: false };
  const r = card.getBoundingClientRect();
  const controls = [...card.querySelectorAll('button, select, input, [role="slider"], .knob, .hb-knob, [data-knob]')].filter(vis);
  const misses = [];
  controls.forEach((c) => {
    const cr = c.getBoundingClientRect();
    const cx = cr.left + cr.width / 2, cy = cr.top + cr.height / 2;
    const hit = document.elementFromPoint(cx, cy);
    if (!hit || !(c === hit || c.contains(hit) || (hit.contains(c) && card.contains(hit))))
      misses.push(`${c.tagName.toLowerCase()} "${(c.textContent || c.getAttribute('aria-label') || '').trim().slice(0, 30)}" -> ${hit ? hit.tagName.toLowerCase() + '.' + hit.className : 'null'}`);
  });
  const clipped = controls.filter((c) => c.textContent.trim() && c.tagName !== 'SELECT' && c.scrollWidth > c.clientWidth + 2)
    .map((c) => `"${c.textContent.trim().slice(0, 30)}" ${c.scrollWidth}>${c.clientWidth}`);
  return { open: true, rect: { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height },
    controls: controls.length, misses, clipped, iw: innerWidth, ih: innerHeight,
    cardScrollOverflow: card.scrollHeight > card.clientHeight + 2 && !['auto', 'scroll'].includes(getComputedStyle(card).overflowY) };
};

/* ---------------- Iteration 3: Pickup select, Preset Browser, Vault amps, amp Speaker Cabinet pills ---------------- */
/* Generic element probe: visibility, rect, viewport containment, ancestor clipping, centre hit-test, text fit. */
const EL_PROBE = (sel, root) => {
  const scope = root ? document.querySelector(root) : document;
  const els = scope ? [...scope.querySelectorAll(sel)] : [];
  const vis = (el) => { const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return false;
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) { const cs = getComputedStyle(e);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false; } return true; };
  const ctx = document.createElement('canvas').getContext('2d');
  return els.map((el) => {
    const r = el.getBoundingClientRect();
    const inVp = r.left >= -0.5 && r.top >= -0.5 && r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5;
    let clippedBy = '';
    for (let a = el.parentElement; a && a !== document.documentElement; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      const ar = a.getBoundingClientRect();
      if (r.left < ar.left - 0.5 || r.right > ar.right + 0.5 || r.top < ar.top - 0.5 || r.bottom > ar.bottom + 0.5) {
        clippedBy = `${a.tagName.toLowerCase()}${a.id ? '#' + a.id : ''}.${String(a.className).trim().split(/\s+/).join('.')}`; break; }
    }
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const hit = document.elementFromPoint(cx, cy);
    const hitOk = !!hit && (hit === el || el.contains(hit) || (hit.tagName === 'LABEL' && hit.contains(el)));
    let textFits = true, textW = 0, avail = 0;
    if (el.tagName === 'SELECT') {
      const cs = getComputedStyle(el);
      ctx.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
      const opt = el.options[el.selectedIndex];
      textW = opt ? ctx.measureText(opt.textContent.trim()).width : 0;
      avail = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      textFits = textW <= avail + 1;
    } else if (el.textContent.trim()) {
      textFits = el.scrollWidth <= el.clientWidth + 2 && (el.clientHeight === 0 || el.scrollHeight <= el.clientHeight + 2);
    }
    return { tag: el.tagName.toLowerCase(), text: (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40), vis: vis(el),
      l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height, cx, cy, inVp, clippedBy, hitOk,
      hitWhat: hit ? `${hit.tagName.toLowerCase()}.${String(hit.className).slice(0, 30)}` : 'null', textFits, textW, avail,
      data: { ...el.dataset }, ariaChecked: el.getAttribute('aria-checked'), ariaSelected: el.getAttribute('aria-selected'),
      title: el.getAttribute('title') || '', value: el.value, disabled: !!el.disabled };
  });
};

/* Iteration 6: wait (rAF, with a timer fallback if frames stall) until `sel` exists, has a non-zero rect that is
 * unchanged for 3 consecutive frames, and elementFromPoint at (fx, fy) of its box lands inside it. Max ~3 s.
 * Returns { ok, x, y, frames, why }. Used before real clicks on elements that were just added or re-laid out. */
async function settleEl(ev, sel, fx, fy) {
  return ev(`new Promise((res) => {
    let last = '', stable = 0, n = 0, why = 'missing';
    const t0 = performance.now();
    const tick = (f) => { let done = false; const go = () => { if (!done) { done = true; f(); } }; requestAnimationFrame(go); setTimeout(go, 50); };
    const step = () => {
      n++;
      const e = document.querySelector(${JSON.stringify(sel)});
      if (e) {
        const r = e.getBoundingClientRect(), k = [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 2)).join(',');
        const x = r.left + r.width * ${fx}, y = r.top + r.height * ${fy}, hit = r.width > 0 && r.height > 0 ? document.elementFromPoint(x, y) : null;
        const ok = !!hit && e.contains(hit);
        why = ok ? 'moving' : 'covered by ' + (hit ? hit.tagName.toLowerCase() + '.' + String(hit.className).slice(0, 30) : 'nothing');
        stable = ok && k === last ? stable + 1 : 0; last = k;
        if (stable >= 3) return res({ ok: true, x, y, frames: n, why: 'settled' });
      }
      if (performance.now() - t0 > 3000) return res({ ok: false, x: 0, y: 0, frames: n, why });
      tick(step);
    };
    tick(step);
  })`);
}

async function iteration3Checks({ vp, ev, mouse, shot, probe, modProbe, closeModShop, cdp, s }) {
  const V = vp.name;
  const elp = async (sel, root) => ev(`(${EL_PROBE.toString()})(${JSON.stringify(sel)}, ${JSON.stringify(root || null)})`);
  const click = async (x, y) => {
    await mouse('mouseMoved', x, y);
    await mouse('mousePressed', x, y, { button: 'left', buttons: 1, clickCount: 1 });
    await mouse('mouseReleased', x, y, { button: 'left', buttons: 0, clickCount: 1 });
  };
  const key = async (k, code, vk) => {
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code, windowsVirtualKeyCode: vk }, s);
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code, windowsVirtualKeyCode: vk }, s);
  };
  const into = (sel) => ev(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (e) e.scrollIntoView({ block: 'nearest', inline: 'nearest' }); return !!e; })()`);
  const fmt = (e) => `${Math.round(e.l)},${Math.round(e.t)} ${Math.round(e.w)}x${Math.round(e.h)}`;
  const pbOpen = () => ev(`(() => { const e = document.querySelector('#hbPresetBrowser'); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; })()`);
  const pbItems = async () => (await elp('#hbPbList .hb-pb-item')).map((x) => ({ i: +x.data.i, title: x.title, text: x.text }));

  /* ---------- 1. #hbPickupSelect: visible, unclipped, changeable ---------- */
  const [pk] = await elp('#hbPickupSelect');
  const nOpts = await ev(`document.querySelectorAll('#hbPickupSelect option').length`);
  check(`${V} pickup select visible + unclipped`, !!pk && pk.vis && pk.inVp && !pk.clippedBy && pk.hitOk && pk.textFits && nOpts >= 11,
    pk ? `${fmt(pk)}, ${nOpts} voicings, value ${pk.value}, text ${Math.round(pk.textW)}/${Math.round(pk.avail)}px${pk.clippedBy ? ', clipped by ' + pk.clippedBy : ''}${pk.hitOk ? '' : ', covered by ' + pk.hitWhat}` : '#hbPickupSelect missing');
  if (pk) {
    const before = await ev(`({ v: document.querySelector('#hbPickupSelect').value, st: window.HypnoBoard.getState().pickup, n: window.HB.bridge.log.length })`);
    const target = (+before.v + 5) % nOpts;
    await click(pk.cx, pk.cy); // real focus click (a native popup may open)
    await key('Escape', 'Escape', 27);
    await ev(`(() => { const e = document.querySelector('#hbPickupSelect'); e.value = '${target}'; e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
    await sleep(120);
    const after = await ev(`({ v: document.querySelector('#hbPickupSelect').value, st: window.HypnoBoard.getState().pickup,
      sent: window.HB.bridge.log.slice(${before.n}).filter((m) => m.type === 'setGlobal' && m.key === 'pickup').map((m) => m.value),
      title: document.querySelector('#hbPickup') ? document.querySelector('#hbPickup').title : '' })`);
    const [pk2] = await elp('#hbPickupSelect');
    check(`${V} pickup select changeable`, after.v === String(target) && after.st === target && after.sent.includes(target) && pk2.textFits && pk2.inVp,
      `${before.v} -> ${after.v} (state ${after.st}, bridge setGlobal pickup ${JSON.stringify(after.sent)}), "${after.title.slice(0, 60)}" text ${Math.round(pk2.textW)}/${Math.round(pk2.avail)}px`);
  }

  /* ---------- 2. Preset Browser: open, bounds, tabs, search, load (pickup follows), Escape ---------- */
  const [pbtn] = await elp('#hbPresetBtn');
  await click(pbtn.cx, pbtn.cy);
  await sleep(250);
  const opened = await pbOpen();
  const [pb] = await elp('#hbPresetBrowser');
  const expanded = await ev(`document.querySelector('#hbPresetBtn').getAttribute('aria-expanded')`);
  check(`${V} preset button opens Preset Browser`, opened && expanded === 'true', `open=${opened}, aria-expanded=${expanded}`);
  check(`${V} Preset Browser inside viewport`, !!pb && pb.vis && pb.inVp, pb ? `${fmt(pb)} vs ${vp.w}x${vp.h}` : 'missing');
  if (opened) {
    const allCount = (await pbItems()).length;
    const tabs = (await elp('#hbPbTabs [data-tab]')).filter((t) => t.vis);
    const tabBad = [], tabInfo = [];
    let nonEmptyTabs = 0;
    for (const t of tabs) {
      await into(`#hbPbTabs [data-tab="${t.data.tab}"]`);
      const [tt] = await elp(`#hbPbTabs [data-tab="${t.data.tab}"]`);
      if (!tt.inVp || tt.clippedBy || !tt.hitOk || !tt.textFits) tabBad.push(`${t.data.tab} ${tt.clippedBy ? 'clipped by ' + tt.clippedBy : tt.hitOk ? (tt.textFits ? 'off-screen' : 'text clipped') : 'covered by ' + tt.hitWhat}`);
      await click(tt.cx, tt.cy);
      await sleep(80);
      const items = await pbItems();
      const sel = await ev(`(document.querySelector('#hbPbTabs [aria-selected="true"]') || {}).dataset?.tab || ''`);
      const badge = await ev(`(() => { const b = document.querySelector('#hbPbTabs [data-tab="${t.data.tab}"] b'); return b ? +b.textContent : -1; })()`);
      const wrong = await ev(`(${JSON.stringify(items.map((x) => x.title))}).filter((ti) => {
        const cat = ti.split(' · ').slice(1).join(' · '); const tb = window.HB.presetTab({ category: cat });
        return ${JSON.stringify(t.data.tab)} !== 'all' && (!tb || tb.id !== ${JSON.stringify(t.data.tab)}); })`);
      if (items.length) nonEmptyTabs++;
      tabInfo.push(`${t.data.tab}:${items.length}`);
      if (sel !== t.data.tab) tabBad.push(`${t.data.tab} not selected after click`);
      if (badge !== items.length) tabBad.push(`${t.data.tab} badge ${badge} != ${items.length} listed`);
      if (wrong.length) tabBad.push(`${t.data.tab} lists foreign ${wrong.slice(0, 2).join(' | ')}`);
      if (t.data.tab === 'all' ? items.length !== allCount : items.length >= allCount) tabBad.push(`${t.data.tab} does not filter (${items.length}/${allCount})`);
    }
    check(`${V} Preset Browser category tabs filter`, tabs.length >= 2 && nonEmptyTabs >= 2 && tabBad.length === 0,
      tabBad.slice(0, 4).join('; ') || `${tabs.length} tabs [${tabInfo.join(' ')}]`);
    // back to All, then search (real text input into the focused search box)
    const [allTab] = await elp('#hbPbTabs [data-tab="all"]');
    if (allTab) { await into('#hbPbTabs [data-tab="all"]'); const [a2] = await elp('#hbPbTabs [data-tab="all"]'); await click(a2.cx, a2.cy); await sleep(80); }
    const [srch] = await elp('#hbPresetSearch');
    await click(srch.cx, srch.cy);
    await cdp.send('Input.insertText', { text: 'bass' }, s);
    await sleep(150);
    const hits = await pbItems();
    const searchBad = await ev(`(() => {
      const HB = window.HB, P = (HB.DSP && HB.DSP.boardPresets) || [], q = 'bass', listed = ${JSON.stringify(hits.map((x) => x.title.split(' · ')[0]))};
      const hay = (p) => [p.name, p.category, HB.PICKUPS[HB.presetPickup(p)], ...(p.slots || []).filter(Boolean).map((sl) => {
        const m = HB.PEDAL_BY_ID[sl.model]; return (sl.model || '') + ' ' + (m ? m.name + ' ' + (m.sub || '') : ''); })].join(' ').toLowerCase();
      const bad = listed.filter((n) => { const p = P.find((x) => x.name === n); return p && hay(p).indexOf(q) < 0; }).map((n) => 'unexpected ' + n);
      const missing = P.filter((p) => p.name.toLowerCase().indexOf(q) >= 0 && !listed.includes(p.name)).map((p) => 'missing ' + p.name);
      return bad.concat(missing); })()`);
    const searchVal = await ev(`document.querySelector('#hbPresetSearch').value`);
    await cdp.send('Input.insertText', { text: 'zqxv' }, s);
    await sleep(120);
    const none = await pbItems();
    const emptyMsg = await ev(`!!document.querySelector('#hbPbList .hb-pb-empty')`);
    check(`${V} Preset Browser search filters`, searchVal === 'bass' && hits.length > 0 && hits.length < allCount && searchBad.length === 0 && none.length === 0 && emptyMsg,
      `"bass" -> ${hits.length}/${allCount}${searchBad.length ? ' ' + searchBad.slice(0, 3).join('; ') : ''}; "basszqxv" -> ${none.length} (empty state ${emptyMsg})`);
    await ev(`(() => { const e = document.querySelector('#hbPresetSearch'); e.value = ''; e.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    await sleep(100);
    await shot(`hypnoboard_${V}_preset_browser.png`, `Preset Browser open (category tabs, search, pickup per preset) @ ${V}`);
    // load a preset by real click: pick one with a different pickup and a free slot (for the Vault test below)
    const cur = await ev(`document.querySelector('#hbPickupSelect').value`);
    const pick = await ev(`(() => { const HB = window.HB, P = (HB.DSP && HB.DSP.boardPresets) || [];
      const items = [...document.querySelectorAll('#hbPbList .hb-pb-item')];
      for (const it of items) { const name = (it.getAttribute('title') || '').split(' · ')[0]; const p = P.find((x) => x.name === name);
        if (!p) continue; const n = (p.slots || []).filter((sl) => sl && HB.PEDAL_BY_ID[sl.model]).length;
        if (String(HB.presetPickup(p)) !== ${JSON.stringify(cur)} && n >= 2 && n <= 10) return { i: it.dataset.i, name, pickup: HB.presetPickup(p), n }; }
      return null; })()`);
    if (pick) {
      await into(`#hbPbList .hb-pb-item[data-i="${pick.i}"]`);
      const [it] = await elp(`#hbPbList .hb-pb-item[data-i="${pick.i}"]`);
      await click(it.cx, it.cy);
      await sleep(350);
    }
    const afterLoad = await ev(`({ v: document.querySelector('#hbPickupSelect').value, name: (document.querySelector('#hbPresetName') || {}).textContent || '',
      pb: !document.querySelector('#hbPresetBrowser').hidden, st: window.HypnoBoard.getState() })`);
    const [pk3] = await elp('#hbPickupSelect');
    check(`${V} pickup select follows loaded preset`, !!pick && afterLoad.v === String(pick.pickup) && afterLoad.v !== cur && pk3.textFits && pk3.inVp,
      pick ? `clicked "${pick.name}": pickup ${cur} -> ${afterLoad.v} (preset voiced for ${pick.pickup}), browser ${afterLoad.pb ? 'still open' : 'closed'}` : 'no preset with a different pickup and a free slot');
    // Escape closes (re-open with a real click first if loading closed it)
    if (!(await pbOpen())) { const [pb2] = await elp('#hbPresetBtn'); await click(pb2.cx, pb2.cy); await sleep(200); }
    const reopened = await pbOpen();
    await key('Escape', 'Escape', 27);
    await sleep(150);
    const closed = !(await pbOpen());
    const exp2 = await ev(`document.querySelector('#hbPresetBtn').getAttribute('aria-expanded')`);
    check(`${V} Escape closes Preset Browser`, reopened && closed && exp2 === 'false', `open before Escape=${reopened}, closed=${closed}, aria-expanded=${exp2}`);
  } else {
    for (const n of ['category tabs filter', 'search filters']) check(`${V} Preset Browser ${n}`, false, 'browser did not open');
    check(`${V} pickup select follows loaded preset`, false, 'browser did not open');
    check(`${V} Escape closes Preset Browser`, false, 'browser did not open');
  }

  /* ---------- 3. Pedal Vault: Amps & Cabs tab lists amp blocks, adding one is clean ---------- */
  const g0 = await probe();
  const [vbtn] = await elp('#hbVaultBtn');
  await click(vbtn.cx, vbtn.cy);
  await sleep(400);
  const [chip] = await elp('#hbVaultCats [data-cat="amp"]');
  let ampModels = [], ampItems = [];
  if (chip) {
    await click(chip.cx, chip.cy);
    await sleep(200);
    ampItems = (await elp('#hbVaultStrip .hb-vault-item')).filter((x) => x.vis);
    ampModels = await ev(`window.HB.PEDALS.filter((p) => p.cat === 'amp').map((p) => p.id)`);
  }
  const [vault] = await elp('#hbVault');
  const vaultOpen = await ev(`document.querySelector('#hbVault').classList.contains('is-open')`);
  const chipSel = chip ? await ev(`document.querySelector('#hbVaultCats [data-cat="amp"]').getAttribute('aria-selected')`) : 'missing';
  const nonAmp = ampItems.filter((x) => !ampModels.includes(x.data.model));
  check(`${V} Vault "Amps & Cabs" tab shows amp blocks`, vaultOpen && !!chip && chipSel === 'true' && vault.inVp && ampModels.length >= 6
    && ampItems.length === ampModels.length && nonAmp.length === 0 && ampItems.every((x) => x.textFits),
    `vault ${vaultOpen ? 'open' : 'CLOSED'} ${vault ? fmt(vault) : ''}, chip "${chip ? chip.text : '?'}" selected=${chipSel}, ${ampItems.length} items [${ampItems.map((x) => x.data.model).join(',')}] of ${ampModels.length} amps${nonAmp.length ? ', non-amp: ' + nonAmp.map((x) => x.data.model).join(',') : ''}`);
  await shot(`hypnoboard_${V}_vault_amps.png`, `Pedal Vault "Amps & Cabs" tab @ ${V}`);
  let added = null;
  if (ampItems.length) {
    const want = ampItems[0].data.model;
    await into(`#hbVaultStrip .hb-vault-item[data-model="${want}"]`);
    const [item] = await elp(`#hbVaultStrip .hb-vault-item[data-model="${want}"]`);
    const n0 = g0.pedals.length, c0 = g0.pedals.filter((p) => p.pedal === want).length, slots0 = g0.pedals.map((p) => p.slot);
    const ok = item && !item.disabled && item.hitOk;
    if (ok) await click(item.cx, item.cy);
    await sleep(350);
    await key('Escape', 'Escape', 27); // close the Vault overlay so the board is probed as the user sees it
    // wait for the slide-out to finish (visibility flips to hidden after the .26 s transform), max 3 s under load
    let vClosed = false;
    for (let i = 0; i < 60 && !vClosed; i++) {
      await sleep(50);
      vClosed = await ev(`(() => { const v = document.querySelector('#hbVault'); return !v.classList.contains('is-open') && getComputedStyle(v).visibility === 'hidden'; })()`);
    }
    await sleep(100);
    const g1 = await probe();
    const fresh = g1.pedals.filter((p) => !slots0.includes(p.slot));
    added = fresh.find((p) => p.pedal === want) || null;
    const off = g1.pedals.filter((p) => p.x < -1 || p.y < -1 || p.x + p.w > vp.w + 1 || p.y + p.h > vp.h + 1);
    const clean = g1.overlaps.length === 0 && g1.clipped.length === 0 && g1.svg0.length === 0 && off.length === 0 && g1.knobHits.length === 0
      && g1.overflow.sw <= g1.overflow.iw + 2 && g1.overflow.sh <= g1.overflow.ih + 2
      && g1.cables.missingFromTo === 0 && g1.cables.missingPairs.length === 0 && g1.cables.endpointMiss.length === 0 && g1.cables.nonEmpty === g1.cables.paths;
    check(`${V} Vault adds an amp cleanly`, ok && vClosed && g1.pedals.length === n0 + 1 && g1.pedals.filter((p) => p.pedal === want).length === c0 + 1 && !!added && clean,
      `${want}: pedals ${n0} -> ${g1.pedals.length}${added ? ` (slot ${added.slot} @${Math.round(added.x)},${Math.round(added.y)} ${Math.round(added.w)}x${Math.round(added.h)})` : ''}, vault ${vClosed ? 'closed by Escape' : 'STILL OPEN'}`
      + [g1.overlaps.length ? ` overlaps: ${g1.overlaps.slice(0, 3).join('; ')}` : '', g1.clipped.length ? ` clipped: ${g1.clipped.slice(0, 3).join('; ')}` : '',
        off.length ? ` off-screen: ${off.map((p) => p.slot).join(',')}` : '', g1.knobHits.length ? ` hits: ${g1.knobHits.slice(0, 2).join('; ')}` : '',
        g1.cables.missingPairs.length ? ` cables missing ${g1.cables.missingPairs.join(',')}` : '', g1.cables.endpointMiss.length ? ` cable ends: ${g1.cables.endpointMiss.slice(0, 2).join('; ')}` : '',
        (g1.overflow.sw > g1.overflow.iw + 2 || g1.overflow.sh > g1.overflow.ih + 2) ? ` page overflow ${g1.overflow.sw}x${g1.overflow.sh}` : ''].join(''));
    await shot(`hypnoboard_${V}_amp_added.png`, `Board after adding ${want} from the Vault @ ${V}`);
  } else {
    check(`${V} Vault adds an amp cleanly`, false, 'no amp items in the Vault');
  }

  /* ---------- 4. Right-click the amp: Mod-Shop with Speaker Cabinet pills fully inside the viewport ---------- */
  if (added) {
    // Iteration 6 flake fix: under heavy load the freshly added amp could still be laying out (or covered by the Vault's
    // slide-out) when the right-click landed. Wait until its element is hit-testable at the click point with a rect that
    // holds still for 3 frames, then click at the settled point and give the card up to 2 s to open. No limit changed.
    const st = await settleEl(ev, `.hb-pedal[data-slot="${added.slot}"]`, 0.5, 0.75);
    const x = st.ok ? st.x : added.x + added.w / 2, y = st.ok ? st.y : added.y + added.h * 0.75;
    await mouse('mouseMoved', x, y);
    await mouse('mousePressed', x, y, { button: 'right', buttons: 2, clickCount: 1 });
    await mouse('mouseReleased', x, y, { button: 'right', buttons: 0, clickCount: 1 });
    await sleep(300);
    let m = await modProbe();
    for (let i = 0; i < 34 && !m.open; i++) { await sleep(50); m = await modProbe(); }
    const pills = (await elp('.hb-cab-pills [data-deep="subdiv"]', '#hbModShop')).filter((p) => p.vis);
    const defCab = await ev(`(window.HB.PEDAL_BY_ID[${JSON.stringify(added.pedal)}] || {}).cab`);
    const checked = pills.map((p, i) => (p.ariaChecked === 'true' ? i : -1)).filter((i) => i >= 0);
    const inCard = (p) => m.open && p.l >= m.rect.l - 0.5 && p.r <= m.rect.r + 0.5 && p.t >= m.rect.t - 0.5 && p.b <= m.rect.b + 0.5;
    const bad = pills.filter((p) => !p.inVp || !inCard(p) || p.clippedBy || !p.hitOk || !p.textFits)
      .map((p) => `"${p.text}" ${fmt(p)}${p.inVp ? '' : ' off-viewport'}${inCard(p) ? '' : ' outside card'}${p.clippedBy ? ' clipped by ' + p.clippedBy : ''}${p.hitOk ? '' : ' covered by ' + p.hitWhat}${p.textFits ? '' : ' text clipped'}`);
    const cardIn = m.open && m.rect.l >= -0.5 && m.rect.t >= -0.5 && m.rect.r <= m.iw + 0.5 && m.rect.b <= m.ih + 0.5;
    check(`${V} right-click amp opens Mod-Shop with Speaker Cabinet pills inside viewport`,
      m.open && cardIn && pills.length === 7 && bad.length === 0 && checked.length === 1 && checked[0] === defCab,
      m.open ? `card ${Math.round(m.rect.l)},${Math.round(m.rect.t)}-${Math.round(m.rect.r)},${Math.round(m.rect.b)} vs ${m.iw}x${m.ih}, ${pills.length} cab pills [${pills.map((p) => p.text).join(' | ')}], checked ${JSON.stringify(checked)} (default ${defCab})${bad.length ? ' — ' + bad.slice(0, 4).join('; ') : ''}` : `no Mod-Shop card (amp ${st.ok ? 'settled' : 'not settled: ' + st.why} after ${st.frames} frames)`);
    if (m.open && pills.length === 7) {
      const tgt = (checked[0] + 3) % 7;
      const n0 = await ev(`window.HB.bridge.log.length`);
      await click(pills[tgt].cx, pills[tgt].cy);
      await sleep(200);
      const now = (await elp('.hb-cab-pills [data-deep="subdiv"]', '#hbModShop')).filter((p) => p.vis);
      const nowChecked = now.map((p, i) => (p.ariaChecked === 'true' ? i : -1)).filter((i) => i >= 0);
      const sent = await ev(`window.HB.bridge.log.slice(${n0}).filter((mm) => mm.type === 'setSlotParam' && mm.param === 'subdiv' && mm.slot === ${+added.slot}).map((mm) => mm.value)`);
      const cabAttr = await ev(`(document.querySelector('#hbModShop .hb-ms-cab') || {}).dataset?.cab`);
      const stillIn = now.length === 7 && now.every((p) => p.inVp && p.hitOk);
      check(`${V} Speaker Cabinet pill click switches the cab`, nowChecked.length === 1 && nowChecked[0] === tgt && sent.length >= 1 && String(cabAttr) === String(tgt) && stillIn,
        `"${pills[tgt].text}": checked ${JSON.stringify(nowChecked)}, card data-cab=${cabAttr}, bridge setSlotParam subdiv ${JSON.stringify(sent)}, pills still inside viewport=${stillIn}`);
      await shot(`hypnoboard_${V}_amp_modshop_cab.png`, `Amp Mod-Shop with Speaker Cabinet pills (slot ${added.slot}, ${added.pedal}) @ ${V}`);
    } else {
      check(`${V} Speaker Cabinet pill click switches the cab`, false, 'Mod-Shop / cab pills not available');
    }
    await closeModShop();
  } else {
    check(`${V} right-click amp opens Mod-Shop with Speaker Cabinet pills inside viewport`, false, 'no amp was added');
    check(`${V} Speaker Cabinet pill click switches the cab`, false, 'no amp was added');
  }
}

/* ---------------- Iteration 4: A/B rig compare, clickable chromatic tuner, knob double-click reset ---------------- */
/* Canonical (key-sorted) JSON of the full board state, so A/B restores are compared exactly. */
const CANON_STATE = `(() => { const c = (o) => Array.isArray(o) ? o.map(c) : (o && typeof o === 'object')
  ? Object.keys(o).sort().reduce((a, k) => { a[k] = c(o[k]); return a; }, {}) : o;
  return JSON.stringify(c(window.HypnoBoard.getState())); })()`;

async function iteration4Checks({ vp, ev, mouse, shot, closeModShop, cdp, s }) {
  const V = vp.name;
  const elp = async (sel, root) => ev(`(${EL_PROBE.toString()})(${JSON.stringify(sel)}, ${JSON.stringify(root || null)})`);
  const click = async (x, y) => {
    await mouse('mouseMoved', x, y);
    await mouse('mousePressed', x, y, { button: 'left', buttons: 1, clickCount: 1 });
    await mouse('mouseReleased', x, y, { button: 'left', buttons: 0, clickCount: 1 });
  };
  const key = async (k, code, vk) => {
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code, windowsVirtualKeyCode: vk }, s);
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code, windowsVirtualKeyCode: vk }, s);
  };
  const fmt = (e) => `${Math.round(e.l)},${Math.round(e.t)} ${Math.round(e.w)}x${Math.round(e.h)}`;
  const state = () => ev(CANON_STATE);
  const logLen = () => ev(`window.HB.bridge.log.length`);
  const logSince = (n) => ev(`window.HB.bridge.log.slice(${n})`);
  const tunerOpen = () => ev(`(() => { const e = document.querySelector('#hbTunerPop'); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; })()`);
  await closeModShop();
  if (await tunerOpen()) { await key('Escape', 'Escape', 27); await sleep(120); }
  // visible, hit-testable pedal controls (knob/fader sliders + power footswitches), current values and defaults
  const controls = async () => ev(`(() => {
    const vis = (el) => { const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return false;
      for (let e = el; e && e.nodeType === 1; e = e.parentElement) { const cs = getComputedStyle(e);
        if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false; } return true; };
    const st = window.HypnoBoard.getState(), out = { knobs: [], power: [] };
    const hitOk = (el, r) => { const h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!h && (h === el || el.contains(h)); };
    document.querySelectorAll('#hbDeck .hb-pedal[data-slot], .hb-pedal[data-slot]').forEach((p) => {
      if (!vis(p) || p.closest('#hbModShop, #hbVault')) return;
      const id = +p.dataset.slot, sl = st.slots[id], m = sl && window.HB.PEDAL_BY_ID[sl.model];
      if (!m) return;
      p.querySelectorAll('.hb-knob[role="slider"][data-ki], .hb-fader[role="slider"][data-ki]').forEach((k) => {
        const r = k.getBoundingClientRect(), ki = +k.dataset.ki;
        if (!vis(k) || !hitOk(k, r)) return;
        out.knobs.push({ slot: id, ki, model: sl.model, label: k.getAttribute('aria-label') || '', v: sl.k[ki], def: m.knobs[ki].def,
          now: +k.getAttribute('aria-valuenow'), cx: r.left + r.width / 2, cy: r.top + r.height / 2 });
      });
      const fs = p.querySelector('[data-action="bypass"]');
      if (fs && vis(fs)) { const r = fs.getBoundingClientRect(); if (hitOk(fs, r))
        out.power.push({ slot: id, model: sl.model, bypass: !!sl.bypass, pressed: fs.getAttribute('aria-pressed'), cx: r.left + r.width / 2, cy: r.top + r.height / 2 }); }
    });
    return out; })()`);
  // real vertical drag on a knob (pointer capture keeps the gesture on the knob even off its bounds)
  const dragKnob = async (k, dy) => {
    await mouse('mouseMoved', k.cx, k.cy);
    await mouse('mousePressed', k.cx, k.cy, { button: 'left', buttons: 1, clickCount: 1 });
    for (let i = 1; i <= 12; i++) { await mouse('mouseMoved', k.cx, k.cy + dy * i / 12, { button: 'left', buttons: 1 }); await sleep(12); }
    await mouse('mouseReleased', k.cx, k.cy + dy, { button: 'left', buttons: 0, clickCount: 1 });
    await sleep(120);
  };
  const knobVal = (slot, ki) => ev(`(() => { const sl = window.HypnoBoard.getState().slots[${slot}]; return sl ? sl.k[${ki}] : null; })()`);
  const knobNow = (slot, ki) => ev(`(() => { const k = document.querySelector('.hb-pedal[data-slot="${slot}"] [data-ki="${ki}"][role="slider"]'); return k ? +k.getAttribute('aria-valuenow') : null; })()`);
  const room = (k, dy) => k.cy + dy > 2 && k.cy + dy < vp.h - 2;

  /* ---------- 1. A/B rig compare: A -> B (copy) -> edit B -> A restores exactly -> B keeps its edits ---------- */
  const abBtn = async (w) => (await elp(`#hbAB [data-ab="${w}"]`))[0];
  const abChecked = () => ev(`[...document.querySelectorAll('#hbAB [data-ab]')].map((b) => b.dataset.ab + '=' + b.getAttribute('aria-checked')).join(',')`);
  let [bA, bB] = [await abBtn('A'), await abBtn('B')];
  check(`${V} A/B buttons visible + hit-testable`, !!bA && !!bB && bA.vis && bB.vis && bA.inVp && bB.inVp && bA.hitOk && bB.hitOk && !bA.clippedBy && !bB.clippedBy && bA.textFits && bB.textFits,
    bA && bB ? `A ${fmt(bA)}, B ${fmt(bB)}${bA.hitOk && bB.hitOk ? '' : ', covered by ' + bA.hitWhat + ' / ' + bB.hitWhat}` : '#hbAB buttons missing');
  if (bA && bB) {
    if ((await ev(`window.HypnoBoard.abState().cur`)) !== 'A') { await click(bA.cx, bA.cy); await sleep(200); }
    const stA = await state();
    const n0 = await logLen();
    await click(bB.cx, bB.cy);
    await sleep(250);
    const ab1 = await ev(`window.HypnoBoard.abState()`), chk1 = await abChecked(), stB0 = await state();
    check(`${V} A/B: switching to a fresh Rig B copies Rig A`, ab1.cur === 'B' && ab1.A && chk1 === 'A=false,B=true' && stB0 === stA,
      `abState ${JSON.stringify(ab1)}, aria ${chk1}, B ${stB0 === stA ? '== A' : 'DIFFERS from A'}`);
    // modify Rig B with real input: drag a knob, toggle another pedal's power footswitch
    const c0 = await controls();
    const kn = c0.knobs.find((k) => room(k, k.v > 0.5 ? 60 : -60));
    let kv = null, pw = null;
    if (kn) { await dragKnob(kn, kn.v > 0.5 ? 60 : -60); kv = await knobVal(kn.slot, kn.ki); }
    const pwr = c0.power.find((p) => !kn || p.slot !== kn.slot) || c0.power[0];
    if (pwr) { await click(pwr.cx, pwr.cy); await sleep(200); pw = (await ev(`window.HypnoBoard.getState().slots[${pwr.slot}]`)).bypass; }
    const stB = await state();
    const edited = !!kn && kv !== null && Math.abs(kv - kn.v) >= 0.1 && !!pwr && pw === !pwr.bypass && stB !== stA;
    check(`${V} A/B: board edits land in Rig B`, edited,
      `${kn ? `knob ${kn.label} (slot ${kn.slot}) ${kn.v.toFixed(3)} -> ${kv === null ? '?' : kv.toFixed(3)}` : 'no draggable knob'}, ${pwr ? `slot ${pwr.slot} ${pwr.model} bypass ${pwr.bypass} -> ${pw}` : 'no power footswitch'}`);
    [bA, bB] = [await abBtn('A'), await abBtn('B')];
    const n1 = await logLen();
    await click(bA.cx, bA.cy);
    await sleep(300);
    const ab2 = await ev(`window.HypnoBoard.abState()`), chk2 = await abChecked(), stA2 = await state();
    const sent = (await logSince(n1)).filter((m) => m.type === 'setBoardState').length;
    const domBack = kn ? (await knobNow(kn.slot, kn.ki)) === Math.round(kn.v * 100) : false;
    const fsBack = pwr ? (await ev(`(() => { const f = document.querySelector('.hb-pedal[data-slot="${pwr.slot}"] [data-action="bypass"]'); return f ? f.getAttribute('aria-pressed') : null; })()`)) === pwr.pressed : false;
    check(`${V} A/B: switching back to Rig A restores the original rig exactly`, ab2.cur === 'A' && chk2 === 'A=true,B=false' && stA2 === stA && sent >= 1 && domBack && fsBack,
      `state ${stA2 === stA ? '== original A' : 'DIFFERS from original A'}, aria ${chk2}, knob face ${domBack ? 'restored' : 'NOT restored'}, power footswitch ${fsBack ? 'restored' : 'NOT restored'}, bridge setBoardState x${sent}`);
    await shot(`hypnoboard_${V}_ab_rig_a.png`, `A/B compare: back on Rig A after editing Rig B @ ${V}`);
    [bA, bB] = [await abBtn('A'), await abBtn('B')];
    await click(bB.cx, bB.cy);
    await sleep(300);
    const stB2 = await state();
    check(`${V} A/B: Rig B keeps its edits`, stB2 === stB && (await ev(`window.HypnoBoard.abState().cur`)) === 'B', stB2 === stB ? 'B == edited B' : 'B lost its edits');
    [bA] = [await abBtn('A')];
    await click(bA.cx, bA.cy);
    await sleep(300);
    check(`${V} A/B: final switch leaves Rig A active and intact`, (await state()) === stA && (await ev(`window.HypnoBoard.abState().cur`)) === 'A',
      `${(await logSince(n0)).filter((m) => m.type === 'setBoardState').length} setBoardState messages over the round trip`);
  } else {
    for (const n of ['switching to a fresh Rig B copies Rig A', 'board edits land in Rig B', 'switching back to Rig A restores the original rig exactly', 'Rig B keeps its edits', 'final switch leaves Rig A active and intact'])
      check(`${V} A/B: ${n}`, false, '#hbAB buttons missing');
  }

  /* ---------- 2. Clickable chromatic tuner: pop-up inside the viewport, Mute toggles cleanly, Escape closes ---------- */
  const [tb] = await elp('#hbTuner');
  check(`${V} tuner button visible + hit-testable`, !!tb && tb.vis && tb.inVp && tb.hitOk && !tb.clippedBy, tb ? `${fmt(tb)}${tb.hitOk ? '' : ', covered by ' + tb.hitWhat}` : '#hbTuner missing');
  if (tb) {
    await ev(`(() => { if (typeof window.__hbTelemetry === 'function') window.__hbTelemetry({ in: [0.4, 0.4], out: [0.5, 0.5], tuner: { hz: 110.0, note: 'A', cents: 2 }, latencyMs: 0, cpu: 3 }); })()`);
    await click(tb.cx, tb.cy);
    await sleep(250);
    const open = await tunerOpen(), exp = await ev(`document.querySelector('#hbTuner').getAttribute('aria-expanded')`);
    const [pop] = await elp('#hbTunerPop');
    const parts = (await elp('#hbTunerPop *')).filter((x) => x.vis);
    const outside = parts.filter((x) => !x.inVp || (pop && (x.l < pop.l - 0.5 || x.r > pop.r + 0.5 || x.t < pop.t - 0.5 || x.b > pop.b + 0.5)));
    const note = await ev(`(document.querySelector('#hbTpNote') || {}).textContent || ''`);
    check(`${V} clicking the tuner opens the pop-up inside the viewport`, open && exp === 'true' && !!pop && pop.vis && pop.inVp && !pop.clippedBy && parts.length >= 3 && outside.length === 0,
      pop ? `pop ${fmt(pop)} vs ${vp.w}x${vp.h}, aria-expanded=${exp}, ${parts.length} parts, note "${note}"${outside.length ? ', outside: ' + outside.slice(0, 3).map((x) => x.tag + ' ' + fmt(x)).join('; ') : ''}` : '#hbTunerPop missing');
    const [mb] = await elp('#hbTpMute');
    const mOk = !!mb && mb.vis && mb.inVp && mb.hitOk && mb.textFits;
    check(`${V} tuner Mute button inside the pop-up, hit-testable`, mOk, mb ? `${fmt(mb)}${mb.hitOk ? '' : ', covered by ' + mb.hitWhat}${mb.textFits ? '' : ', text clipped'}` : '#hbTpMute missing');
    await shot(`hypnoboard_${V}_tuner_pop.png`, `Chromatic tuner pop-up open @ ${V}`);
    if (mOk) {
      const mstate = () => ev(`({ pressed: document.querySelector('#hbTpMute').getAttribute('aria-pressed'), btn: document.querySelector('#hbTuner').classList.contains('is-muted'),
        pop: document.querySelector('#hbTunerPop').classList.contains('is-muted') })`);
      const m0 = await mstate();
      const seq = [];
      for (let i = 0; i < 2; i++) {
        const n = await logLen();
        const [m] = await elp('#hbTpMute');
        await click(m.cx, m.cy);
        await sleep(150);
        const st = await mstate();
        const msgs = (await logSince(n)).filter((x) => x.type === 'setGlobal' && x.key === 'tunerMute').map((x) => x.value);
        seq.push({ st, msgs, open: await tunerOpen() });
      }
      const want1 = m0.pressed !== 'true', ok = m0.pressed === 'false' && !m0.btn && !m0.pop
        && seq[0].st.pressed === String(want1) && seq[0].st.btn === want1 && seq[0].st.pop === want1 && JSON.stringify(seq[0].msgs) === JSON.stringify([want1]) && seq[0].open
        && seq[1].st.pressed === String(!want1) && seq[1].st.btn === !want1 && seq[1].st.pop === !want1 && JSON.stringify(seq[1].msgs) === JSON.stringify([!want1]) && seq[1].open;
      check(`${V} tuner Mute toggles cleanly (on, then off)`, ok,
        `start aria-pressed=${m0.pressed}; click 1 -> ${seq[0].st.pressed} (tuner muted class ${seq[0].st.btn}, bridge tunerMute ${JSON.stringify(seq[0].msgs)}, pop ${seq[0].open ? 'open' : 'CLOSED'}); click 2 -> ${seq[1].st.pressed} (${seq[1].st.btn}, ${JSON.stringify(seq[1].msgs)}, pop ${seq[1].open ? 'open' : 'CLOSED'})`);
    } else {
      check(`${V} tuner Mute toggles cleanly (on, then off)`, false, 'Mute button not reachable');
    }
    await key('Escape', 'Escape', 27);
    await sleep(150);
    const closed = !(await tunerOpen()), exp2 = await ev(`document.querySelector('#hbTuner').getAttribute('aria-expanded')`);
    check(`${V} Escape closes the tuner pop-up`, open && closed && exp2 === 'false', `closed=${closed}, aria-expanded=${exp2}`);
  } else {
    for (const n of ['clicking the tuner opens the pop-up inside the viewport', 'tuner Mute button inside the pop-up, hit-testable', 'tuner Mute toggles cleanly (on, then off)', 'Escape closes the tuner pop-up'])
      check(`${V} ${n}`, false, '#hbTuner missing');
  }

  /* ---------- 3. Knob double-click reset: a real drag moves it off its default, a real double-click glides it back ---------- */
  const c1 = await controls();
  const dyFor = (k) => (k.def > 0.5 ? 60 : -60); // away from the default, toward the far end (>= 0.375 of travel)
  const kd = c1.knobs.find((k) => Math.abs(k.v - k.def) < 0.005 && room(k, dyFor(k)));
  if (kd) {
    const dy = dyFor(kd);
    const n = await logLen();
    await dragKnob(kd, dy);
    const v1 = await knobVal(kd.slot, kd.ki), now1 = await knobNow(kd.slot, kd.ki);
    const msgs = (await logSince(n)).filter((m) => m.slot === kd.slot && m.param === `k${kd.ki}`);
    const begin = msgs.findIndex((m) => m.type === 'paramBegin'), end = msgs.findIndex((m) => m.type === 'paramEnd');
    const sets = msgs.filter((m) => m.type === 'setSlotParam');
    check(`${V} knob drag changes its value`, Math.abs(v1 - kd.def) >= 0.3 && now1 === Math.round(v1 * 100) && begin >= 0 && end > begin && sets.length >= 1,
      `${kd.label} (slot ${kd.slot} k${kd.ki}): default ${kd.def} -> ${v1.toFixed(3)} after ${dy > 0 ? 'a downward' : 'an upward'} ${Math.abs(dy)} px drag, aria-valuenow ${now1}, bridge paramBegin/${sets.length} setSlotParam/paramEnd`);
    const n2 = await logLen();
    const x = kd.cx, y = kd.cy;
    await mouse('mouseMoved', x, y);
    await mouse('mousePressed', x, y, { button: 'left', buttons: 1, clickCount: 1 });
    await mouse('mouseReleased', x, y, { button: 'left', buttons: 0, clickCount: 1 });
    await mouse('mousePressed', x, y, { button: 'left', buttons: 1, clickCount: 2 });
    await mouse('mouseReleased', x, y, { button: 'left', buttons: 0, clickCount: 2 });
    await sleep(450); // ~170 ms glide
    const v2 = await knobVal(kd.slot, kd.ki), now2 = await knobNow(kd.slot, kd.ki);
    const m2 = (await logSince(n2)).filter((m) => m.slot === kd.slot && m.param === `k${kd.ki}`);
    const lastSet = m2.filter((m) => m.type === 'setSlotParam').pop();
    check(`${V} knob double-click resets it to its default`, Math.abs(v2 - kd.def) < 1e-6 && now2 === Math.round(kd.def * 100) && !!lastSet && Math.abs(lastSet.value - kd.def) < 1e-4
      && m2.some((m) => m.type === 'paramEnd'),
      `${kd.label}: ${v1.toFixed(3)} -> ${v2.toFixed(4)} (default ${kd.def}), aria-valuenow ${now2}, last setSlotParam ${lastSet ? lastSet.value : 'none'}`);
    await shot(`hypnoboard_${V}_knob_reset.png`, `Knob back on its default after a double-click @ ${V}`);
  } else {
    check(`${V} knob drag changes its value`, false, `no hit-testable knob at its default with ${60}px of drag room (${c1.knobs.length} knobs)`);
    check(`${V} knob double-click resets it to its default`, false, 'no knob to test');
  }
}

/* ---------------- main ---------------- */
/* ---------------- Iteration 5: Deck Finish switcher + User Presets (real CDP mouse / keyboard input) ---------------- */
const RIG_PROJ = `(() => { const st = window.HypnoBoard.getState(), r3 = (v) => Math.round(+v * 1000) / 1000;
  const slots = [].concat(st.rows[0] || [], st.rows[1] || []).map((id) => { const s = st.slots[id] || {}, d = s.deep || {};
    return { model: s.model, bypass: !!s.bypass, engine: s.engine | 0, k: (s.k || []).map(r3),
      deep: Object.keys(d).sort().filter((k) => typeof d[k] === 'number').map((k) => k + '=' + r3(d[k])).join(',') }; });
  return JSON.stringify({ flow: st.flow, pickup: st.pickup | 0, mix: r3(st.mix), level: r3(st.level), rows: (st.rows || []).map((r) => r.length), slots }); })()`;

async function iteration5Checks({ vp, ev, mouse, shot, closeModShop, cdp, s, reload }) {
  const V = vp.name;
  const DECKS = [['tweed', 'Vintage Tweed'], ['walnut', 'Walnut Boutique'], ['carbon', 'Stage Carbon'], ['pedaltrain', 'Dark Pedaltrain']];
  const elp = async (sel, root) => ev(`(${EL_PROBE.toString()})(${JSON.stringify(sel)}, ${JSON.stringify(root || null)})`);
  const click = async (x, y) => {
    await mouse('mouseMoved', x, y);
    await mouse('mousePressed', x, y, { button: 'left', buttons: 1, clickCount: 1 });
    await mouse('mouseReleased', x, y, { button: 'left', buttons: 0, clickCount: 1 });
  };
  const key = async (k, code, vk) => {
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code, windowsVirtualKeyCode: vk }, s);
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code, windowsVirtualKeyCode: vk }, s);
  };
  const fmt = (e) => `${Math.round(e.l)},${Math.round(e.t)} ${Math.round(e.w)}x${Math.round(e.h)}`;
  const pbOpen = () => ev(`(() => { const e = document.querySelector('#hbPresetBrowser'); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; })()`);
  const openPB = async () => {
    if (await pbOpen()) return true;
    const b = (await elp('#hbPresetBtn'))[0];
    if (!b || !b.hitOk) return false;
    await click(b.cx, b.cy);
    await sleep(250);
    return pbOpen();
  };
  const closePB = async () => { if (await pbOpen()) { await key('Escape', 'Escape', 27); await sleep(150); } };
  const deckState = () => ev(`(() => { const app = document.querySelector('#hbApp'), d = document.querySelector('#hbDeck');
    const cs = d ? getComputedStyle(d) : null;
    let ls = null; try { ls = localStorage.getItem('hypnoboard.deck'); } catch (e) { ls = 'ERR'; }
    return { attr: app ? app.dataset.deck : null, ls,
      checked: [...document.querySelectorAll('#hbDeckSw [data-deck]')].filter((b) => b.getAttribute('aria-checked') === 'true').map((b) => b.dataset.deck),
      look: cs ? cs.backgroundImage + '|' + cs.backgroundColor + '|' + cs.borderColor : '' }; })()`);
  await closeModShop();

  /* ---------- 1. Deck Finish switcher: each finish applies data-deck on #hbApp, restyles the deck, persists on reload ---------- */
  const opened = await openPB();
  const btns = opened ? await elp('#hbDeckSw [data-deck]') : [];
  const labels = btns.map((b) => `${b.data.deck}:${(b.title || '').split(' · ')[0]}`).sort().join(',');
  const want = DECKS.map(([id, l]) => `${id}:${l}`).sort().join(',');
  const btnBad = btns.filter((b) => !b.vis || !b.inVp || !b.hitOk || b.clippedBy).map((b) => `${b.data.deck} ${fmt(b)}${b.hitOk ? '' : ' covered by ' + b.hitWhat}${b.clippedBy ? ' clipped by ' + b.clippedBy : ''}`);
  check(`${V} Deck Finish switcher shows the 4 finishes, all hit-testable`, opened && btns.length === 4 && labels === want && btnBad.length === 0,
    opened ? `${labels || 'none'}${btnBad.length ? ' — ' + btnBad.join('; ') : ''}` : 'Preset Browser did not open');
  const looks = {};
  for (const [id, label] of DECKS) {
    let applied = false, persisted = false, det = '';
    if (await openPB()) {
      const b = (await elp(`#hbDeckSw [data-deck="${id}"]`))[0];
      if (b && b.hitOk) {
        await click(b.cx, b.cy);
        await sleep(200);
        const d1 = await deckState();
        looks[id] = d1.look;
        applied = d1.attr === id && d1.ls === id && d1.checked.length === 1 && d1.checked[0] === id && (await pbOpen());
        det = `data-deck=${d1.attr}, saved=${d1.ls}, aria-checked=[${d1.checked}]`;
        await shot(`hypnoboard_${V}_deck_${id}.png`, `Deck Finish "${label}" applied @ ${V}`);
        const rl = await reload();
        const d2 = await deckState();
        persisted = rl && d2.attr === id && d2.ls === id && d2.checked.length === 1 && d2.checked[0] === id && d2.look === d1.look;
        det += ` -> after reload data-deck=${d2.attr}, aria-checked=[${d2.checked}], look ${d2.look === d1.look ? 'same' : 'CHANGED'}`;
      } else det = b ? `button covered by ${b.hitWhat}` : 'button missing';
    } else det = 'Preset Browser did not open';
    check(`${V} Deck Finish "${label}" applies data-deck="${id}" on #hbApp`, applied, det);
    check(`${V} Deck Finish "${label}" persists across reload`, persisted, det);
  }
  const lookSet = new Set(Object.values(looks));
  check(`${V} the 4 deck finishes look different`, Object.keys(looks).length === 4 && lookSet.size === 4, `${lookSet.size} distinct deck backgrounds of ${Object.keys(looks).length}`);

  /* ---------- 2. User Presets: save a named preset -> listed in the User tab -> load restores it -> survives reload -> two-click delete ---------- */
  const NAME = `QA Bench ${V}`;
  const users = () => ev(`(() => { let raw = null; try { raw = JSON.parse(localStorage.getItem('hypnoboard.userPresets.v1') || '[]'); } catch (e) { raw = null; }
    return Array.isArray(raw) ? raw.map((u) => u && u.name) : null; })()`);
  const listed = () => ev(`[...document.querySelectorAll('#hbPbList .hb-pb-item.is-user .hb-pb-name')].map((e) => e.textContent.trim())`);
  const userBadge = () => ev(`(() => { const t = document.querySelector('#hbPbTabs [data-tab="user"] b'); return t ? +t.textContent : null; })()`);
  const tabSel = (t) => ev(`(() => { const e = document.querySelector('#hbPbTabs [data-tab="${t}"]'); return e ? e.getAttribute('aria-selected') : null; })()`);
  const clickTab = async (t) => { const b = (await elp(`#hbPbTabs [data-tab="${t}"]`))[0]; if (!b || !b.hitOk) return false; await click(b.cx, b.cy); await sleep(200); return (await tabSel(t)) === 'true'; };
  const userItem = async () => (await elp('#hbPbList .hb-pb-item.is-user')).filter((e) => e.title.split(' · ')[0] === NAME)[0];
  const delBtn = async () => (await elp(`#hbPbList .hb-pb-del[aria-label="Delete User preset ${NAME}"]`))[0];
  const rig0 = await ev(RIG_PROJ), users0 = (await users()) || [];
  const nPedals = (await ev(`window.HypnoBoard.getState().rows.flat().length`)) | 0;
  let saved = false, savedDet = 'Preset Browser did not open';
  if (await openPB()) {
    const inp = (await elp('#hbUserName'))[0], sv = (await elp('#hbUserSave'))[0];
    if (inp && sv && inp.hitOk && sv.hitOk) {
      await click(inp.cx, inp.cy);
      await sleep(60);
      await cdp.send('Input.insertText', { text: NAME }, s);
      const typed = await ev(`document.querySelector('#hbUserName').value`);
      const sv2 = (await elp('#hbUserSave'))[0];
      await click(sv2.cx, sv2.cy);
      await sleep(300);
      const it = await userItem(), u1 = (await users()) || [], st = await ev(`window.HypnoBoard.getState()`);
      const names = await listed(), badge = await userBadge();
      saved = typed === NAME && nPedals > 0 && (await pbOpen()) && (await tabSel('user')) === 'true' && !!it && it.vis && it.hitOk && it.textFits === true
        && names.includes(NAME) && badge === names.length && u1.filter((n) => n === NAME).length === 1 && u1.length === users0.length + 1
        && st.preset === -1 && st.presetName === NAME && (await ev(`document.querySelector('#hbUserName').value`)) === '';
      savedDet = `typed "${typed}", User tab ${await tabSel('user')}, listed [${names.join(' | ')}], badge ${badge}, stored ${u1.length} (was ${users0.length}), board name "${st.presetName}"`
        + (it ? `, item ${fmt(it)}${it.hitOk ? '' : ' covered by ' + it.hitWhat}` : ', item missing');
      await shot(`hypnoboard_${V}_user_preset_saved.png`, `User preset "${NAME}" saved and listed in the User tab @ ${V}`);
    } else savedDet = `name field / Save button not hit-testable (${inp ? inp.hitWhat : 'no #hbUserName'}, ${sv ? sv.hitWhat : 'no #hbUserSave'})`;
  }
  check(`${V} saving a named User preset lists it in the User tab`, saved, savedDet);

  // switch to a different factory preset, then load the User preset back
  let changed = false, chDet = 'no factory preset changed the board';
  for (let tries = 0; tries < 3 && !changed; tries++) {
    if (!(await openPB()) || !(await clickTab('all'))) { chDet = 'Preset Browser / All tab not reachable'; break; }
    const items = (await elp('#hbPbList .hb-pb-item[data-i]')).filter((e) => e.vis && e.hitOk && e.inVp);
    const f = items[tries];
    if (!f) break;
    await click(f.cx, f.cy);
    await sleep(300);
    changed = (await ev(RIG_PROJ)) !== rig0 && !(await pbOpen());
    chDet = `factory "${f.title.split(' · ')[0]}" loaded, board ${changed ? 'changed' : 'unchanged'}`;
  }
  let restored = false, rsDet = chDet;
  if (changed && (await openPB()) && (await clickTab('user'))) {
    const it = await userItem();
    if (it && it.hitOk) {
      const n0 = await ev(`window.HB.bridge.log.length`);
      await click(it.cx, it.cy);
      await sleep(350);
      const st = await ev(`window.HypnoBoard.getState()`), rig1 = await ev(RIG_PROJ);
      const sent = (await ev(`window.HB.bridge.log.slice(${n0})`)).filter((m) => m.type === 'setBoardState').length;
      restored = rig1 === rig0 && st.preset === -1 && st.presetName === NAME && !(await pbOpen()) && sent >= 1;
      rsDet = `${chDet}; User preset click: rig ${rig1 === rig0 ? '== saved rig' : 'DIFFERS from saved rig'}, board name "${st.presetName}", browser ${(await pbOpen()) ? 'still open' : 'closed'}, setBoardState x${sent}`;
      await shot(`hypnoboard_${V}_user_preset_loaded.png`, `User preset "${NAME}" loaded back onto the board @ ${V}`);
    } else rsDet = `${chDet}; User preset item ${it ? 'covered by ' + it.hitWhat : 'missing'}`;
  }
  check(`${V} loading the User preset restores the saved rig exactly`, changed && restored, rsDet);

  const rl = await reload();
  let kept = false;
  if (rl && (await openPB()) && (await clickTab('user'))) kept = !!(await userItem()) && (await listed()).includes(NAME);
  check(`${V} User preset survives a reload`, kept, kept ? `"${NAME}" still in the User tab` : `"${NAME}" missing after reload`);

  // two-click delete: the first click only arms the bin, the second removes exactly this preset
  let delOk = false, delDet = 'User preset not listed';
  const d1 = await delBtn();
  if (kept && d1) {
    const before = (await users()) || [], nList = (await listed()).length;
    await click(d1.cx, d1.cy);
    await sleep(150);
    const armed = await ev(`(() => { const b = document.querySelector('#hbPbList .hb-pb-del[aria-label="Delete User preset ${NAME}"]'); return !!b && b.classList.contains('is-armed'); })()`);
    const still = (await listed()).includes(NAME) && ((await users()) || []).includes(NAME);
    const d2 = await delBtn();
    if (d2 && d2.hitOk) { await click(d2.cx, d2.cy); await sleep(250); }
    const after = (await users()) || [], names = await listed(), badge = await userBadge();
    const others = before.filter((n) => n !== NAME).join('|') === after.join('|');
    delOk = d1.hitOk && armed && still && !!d2 && !names.includes(NAME) && !after.includes(NAME) && after.length === before.length - 1 && others
      && names.length === nList - 1 && badge === names.length && (await pbOpen());
    delDet = `bin ${fmt(d1)}${d1.hitOk ? '' : ' covered by ' + d1.hitWhat}; 1st click armed=${armed}, still listed=${still}; 2nd click: listed [${names.join(' | ')}], stored ${after.length} (was ${before.length}), others kept=${others}, badge ${badge}`;
  }
  check(`${V} two-click delete removes the User preset cleanly`, delOk, delDet);
  await closePB();
}

/* ---------------- Iteration 6: Preset Favorites + Inspire Me randomizer (real CDP mouse / keyboard input) ---------------- */
async function iteration6Checks({ vp, ev, mouse, shot, probe, closeModShop, cdp, s, reload }) {
  const V = vp.name, FAV_LS = 'hypnoboard.favorites.v1';
  const elp = async (sel, root) => ev(`(${EL_PROBE.toString()})(${JSON.stringify(sel)}, ${JSON.stringify(root || null)})`);
  const click = async (x, y) => {
    await mouse('mouseMoved', x, y);
    await mouse('mousePressed', x, y, { button: 'left', buttons: 1, clickCount: 1 });
    await mouse('mouseReleased', x, y, { button: 'left', buttons: 0, clickCount: 1 });
  };
  const key = async (k, code, vk) => {
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code, windowsVirtualKeyCode: vk }, s);
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code, windowsVirtualKeyCode: vk }, s);
  };
  const into = (sel) => ev(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (e) e.scrollIntoView({ block: 'nearest', inline: 'nearest' }); return !!e; })()`);
  const fmt = (e) => `${Math.round(e.l)},${Math.round(e.t)} ${Math.round(e.w)}x${Math.round(e.h)}`;
  const pbOpen = () => ev(`(() => { const e = document.querySelector('#hbPresetBrowser'); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; })()`);
  const openPB = async () => {
    if (await pbOpen()) return true;
    const b = (await elp('#hbPresetBtn'))[0];
    if (!b || !b.hitOk) return false;
    await click(b.cx, b.cy);
    await sleep(250);
    return pbOpen();
  };
  const closePB = async () => { if (await pbOpen()) { await key('Escape', 'Escape', 27); await sleep(150); } };
  const realClick = async (sel) => { // scroll into view, settle, then a real click at the element's centre
    await into(sel);
    const st = await settleEl(ev, sel, 0.5, 0.5);
    if (!st.ok) return `${sel} not clickable (${st.why})`;
    await click(st.x, st.y);
    return '';
  };
  const favState = () => ev(`(() => { let ls = null; try { ls = JSON.parse(localStorage.getItem(${JSON.stringify(FAV_LS)}) || '[]'); } catch (e) { ls = 'ERR'; }
    const items = [...document.querySelectorAll('#hbPbList .hb-pb-item')].map((it) => (it.getAttribute('title') || '').split(' · ')[0]);
    const stars = [...document.querySelectorAll('#hbPbList .hb-pb-star')].map((b) => ({ k: b.dataset.fav, on: b.getAttribute('aria-pressed') === 'true' }));
    const fb = document.querySelector('#hbPbFav');
    return { ls, items, stars, favOnly: fb ? fb.getAttribute('aria-pressed') : null, badge: +((document.querySelector('#hbPbFavN') || {}).textContent || -1),
      empty: !!document.querySelector('#hbPbList .hb-pb-empty') }; })()`);
  const starSel = (k) => `#hbPbList .hb-pb-star[data-fav=${JSON.stringify(k)}]`;
  await closeModShop();

  /* ---------- 1. Favorites: star a factory preset, filter by Favorites, it appears; survives a reload; unstar ---------- */
  let favOk = false, favDet = 'Preset Browser did not open', listOk = false, listDet = 'not reached', keepOk = false, keepDet = 'not reached',
    unOk = false, unDet = 'not reached';
  if (await openPB()) {
    // known start: All tab, empty search, Favorites filter off
    await ev(`(() => { const e = document.querySelector('#hbPresetSearch'); e.value = ''; e.dispatchEvent(new Event('input', { bubbles: true })); })()`);
    if ((await ev(`document.querySelector('#hbPbFav').getAttribute('aria-pressed')`)) === 'true') await realClick('#hbPbFav');
    await realClick('#hbPbTabs [data-tab="all"]');
    await sleep(120);
    const f0 = await favState();
    const allN = f0.items.length;
    const target = f0.stars.find((x) => x.k.startsWith('f:') && !x.on);
    if (target) {
      const name = target.k.slice(2);
      const [st0] = await elp(starSel(target.k));
      const err = await realClick(starSel(target.k));
      await sleep(200);
      const f1 = await favState();
      const s1 = f1.stars.find((x) => x.k === target.k);
      const [st1] = await elp(starSel(target.k));
      favOk = !err && !!st0 && !!s1 && s1.on && Array.isArray(f1.ls) && f1.ls.includes(target.k) && f1.ls.length === f0.ls.length + 1
        && f1.badge === f0.badge + 1 && f1.items.length === allN && f1.favOnly === 'false' && !!st1 && st1.inVp && st1.hitOk;
      favDet = `"${name}" star ${st0 ? fmt(st0) : '?'}${err ? ' ' + err : ''}: aria-pressed ${s1 ? s1.on : '?'}, stored ${JSON.stringify(f1.ls)}, badge ${f0.badge} -> ${f1.badge}, list ${allN} -> ${f1.items.length}`;

      // Favorites filter: only starred presets, ours included, count == badge
      const errF = await realClick('#hbPbFav');
      await sleep(200);
      const f2 = await favState();
      const notFav = f2.stars.filter((x) => !x.on).map((x) => x.k);
      listOk = !errF && f2.favOnly === 'true' && f2.items.includes(name) && f2.items.length === f2.badge && f2.items.length < allN && notFav.length === 0
        && f2.items.length === f2.ls.filter((k) => f2.stars.some((x) => x.k === k)).length;
      listDet = `filter aria-pressed=${f2.favOnly}, listed [${f2.items.slice(0, 6).join(' | ')}] (${f2.items.length}, badge ${f2.badge}, of ${allN})${notFav.length ? ', un-starred listed: ' + notFav.slice(0, 3).join(',') : ''}${errF ? ' ' + errF : ''}`;
      await shot(`hypnoboard_${V}_favorites.png`, `Preset Browser filtered to Favorites ("${name}" starred) @ ${V}`);

      // reload: the star and the stored list come back (Favorites filter itself is per-session)
      await closePB();
      const rl = await reload();
      if (rl && (await openPB())) {
        await realClick('#hbPbTabs [data-tab="all"]');
        await sleep(120);
        const f3 = await favState();
        const s3 = f3.stars.find((x) => x.k === target.k);
        keepOk = !!s3 && s3.on && Array.isArray(f3.ls) && f3.ls.includes(target.k) && f3.badge === f2.badge;
        keepDet = `after reload "${name}" star ${s3 ? 'aria-pressed ' + s3.on : 'missing'}, badge ${f3.badge}, stored ${JSON.stringify(f3.ls)}`;
        // unstar from inside the Favorites view: it leaves the list, storage and badge return to the start
        if ((await ev(`document.querySelector('#hbPbFav').getAttribute('aria-pressed')`)) !== 'true') await realClick('#hbPbFav');
        await sleep(150);
        const errU = await realClick(starSel(target.k));
        await sleep(200);
        const f4 = await favState();
        const errOff = await realClick('#hbPbFav');
        await sleep(200);
        const f5 = await favState();
        unOk = !errU && !errOff && !f4.items.includes(name) && Array.isArray(f4.ls) && !f4.ls.includes(target.k)
          && JSON.stringify(f4.ls) === JSON.stringify(f0.ls) && f4.badge === f0.badge && f4.items.length === f4.badge && (f4.items.length > 0 || f4.empty)
          && f5.favOnly === 'false' && f5.items.length === allN && f5.stars.filter((x) => x.on).length === f0.stars.filter((x) => x.on).length;
        unDet = `unstar in Favorites view: listed [${f4.items.slice(0, 4).join(' | ')}]${f4.empty ? ' (empty state)' : ''}, stored ${JSON.stringify(f4.ls)}, badge ${f4.badge}; filter off -> ${f5.items.length}/${allN} listed${errU || errOff ? ' ' + errU + errOff : ''}`;
      } else keepDet = 'reload or Preset Browser failed';
    } else favDet = `no un-starred factory preset listed (${f0.stars.length} stars)`;
  }
  check(`${V} star adds a preset to Favorites`, favOk, favDet);
  check(`${V} Favorites filter lists exactly the starred presets`, listOk, listDet);
  check(`${V} Favorites survive a reload`, keepOk, keepDet);
  check(`${V} unstar removes the preset from Favorites`, unOk, unDet);

  /* ---------- 2. Inspire Me: each click builds a valid multi-block serial board with intact cables and 0 overlaps ---------- */
  const RUNS = 3, rigs = [], bad = [];
  for (let r = 0; r < RUNS; r++) {
    if (!(await openPB())) { bad.push(`run ${r + 1}: Preset Browser did not open`); break; }
    const rig0 = await ev(RIG_PROJ), n0 = await ev(`window.HB.bridge.log.length`);
    const err = await realClick('#hbInspire');
    await sleep(400);
    const st = await ev(`(() => { const st = window.HypnoBoard.getState(), ids = [].concat(st.rows[0] || [], st.rows[1] || []);
      const models = ids.map((id) => (st.slots[id] || {}).model);
      return { preset: st.preset, name: st.presetName, flow: st.flow, pickup: st.pickup, models,
        known: models.every((m) => !!window.HB.PEDAL_BY_ID[m]), amps: models.filter((m) => (window.HB.PEDAL_BY_ID[m] || {}).cat === 'amp').length,
        bypassed: ids.filter((id) => (st.slots[id] || {}).bypass).length, input: (document.querySelector('#hbUserName') || {}).value || '',
        npick: document.querySelectorAll('#hbPickupSelect option').length }; })()`);
    const rig1 = await ev(RIG_PROJ);
    const sent = (await ev(`window.HB.bridge.log.slice(${n0})`)).filter((m) => m.type === 'setBoardState').length;
    await closePB();
    // the board must be laid out before probing: wait for the last pedal to settle
    const lastSel = (await ev(`(() => { const p = [...document.querySelectorAll('.hb-pedal[data-slot]')]; return p.length ? '.hb-pedal[data-slot="' + p[p.length - 1].dataset.slot + '"]' : ''; })()`));
    if (lastSel) await settleEl(ev, lastSel, 0.5, 0.2);
    const g = await probe();
    const dom = g.pedals.map((p) => p.pedal);
    const off = g.pedals.filter((p) => p.x < -1 || p.y < -1 || p.x + p.w > vp.w + 1 || p.y + p.h > vp.h + 1);
    const why = [];
    if (err) why.push(err);
    if (!(st.models.length >= 4 && st.models.length <= 6)) why.push(`${st.models.length} blocks (want 4-6)`);
    if (!st.known) why.push('unknown model');
    if (st.amps !== 1) why.push(`${st.amps} amps (want 1)`);
    if (st.bypassed) why.push(`${st.bypassed} bypassed`);
    if (st.flow !== 'serial') why.push(`flow ${st.flow}`);
    if (st.preset !== -1 || !st.name || st.input !== st.name) why.push(`name "${st.name}" / input "${st.input}" / preset ${st.preset}`);
    if (!(st.pickup >= 0 && st.pickup < st.npick)) why.push(`pickup ${st.pickup}`);
    if (rig1 === rig0 || rigs.includes(rig1)) why.push('board did not change');
    if (sent < 1) why.push('no setBoardState');
    if (dom.join(',') !== st.models.join(',')) why.push(`DOM [${dom.join(',')}] != state [${st.models.join(',')}]`);
    if (g.overlaps.length) why.push(`overlaps: ${g.overlaps.slice(0, 2).join('; ')}`);
    if (g.clipped.length) why.push(`clipped: ${g.clipped.slice(0, 2).join('; ')}`);
    if (g.svg0.length) why.push(`collapsed svg: ${g.svg0.slice(0, 2).join('; ')}`);
    if (off.length) why.push(`off-screen slots ${off.map((p) => p.slot).join(',')}`);
    if (g.knobHits.length) why.push(`hits: ${g.knobHits.slice(0, 2).join('; ')}`);
    if (g.overflow.sw > g.overflow.iw + 2 || g.overflow.sh > g.overflow.ih + 2) why.push(`page overflow ${g.overflow.sw}x${g.overflow.sh}`);
    if (g.cables.missingFromTo || g.cables.missingPairs.length || g.cables.endpointMiss.length || g.cables.nonEmpty !== g.cables.paths
      || g.cables.paths < g.pedals.length - 1) why.push(`cables ${g.cables.paths} paths / ${g.cables.nonEmpty} drawn for ${g.pedals.length} pedals${g.cables.missingPairs.length ? ', missing ' + g.cables.missingPairs.join(',') : ''}${g.cables.endpointMiss.length ? ', ends off: ' + g.cables.endpointMiss.slice(0, 2).join('; ') : ''}`);
    rigs.push(rig1);
    const line = `"${st.name}" pickup ${st.pickup} [${st.models.join(' > ')}]`;
    if (why.length) bad.push(`run ${r + 1} ${line}: ${why.join('; ')}`);
    else if (r === 0) await shot(`hypnoboard_${V}_inspire_me.png`, `Board after Inspire Me: ${line} @ ${V}`);
    if (!why.length) console.log(`    inspire run ${r + 1}: ${line}, ${g.cables.paths} cables`);
  }
  check(`${V} Inspire Me builds ${RUNS} valid multi-block boards (1 amp, intact cables, 0 overlaps)`, bad.length === 0 && rigs.length === RUNS,
    bad.slice(0, 3).join(' || ') || `${RUNS} rigs, all clean`);
}

/* ---------------- Iteration 7: Vault search + Patch Cable styles (real CDP mouse / keyboard + reloads) ---------------- */
async function iteration7Checks({ vp, ev, mouse, shot, closeModShop, cdp, s, reload }) {
  const V = vp.name;
  const elp = async (sel) => ev(`(${EL_PROBE.toString()})(${JSON.stringify(sel)}, null)`);
  const click = async (x, y) => {
    await mouse('mouseMoved', x, y);
    await mouse('mousePressed', x, y, { button: 'left', buttons: 1, clickCount: 1 });
    await mouse('mouseReleased', x, y, { button: 'left', buttons: 0, clickCount: 1 });
  };
  const key = async (k, code, vk) => {
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code, windowsVirtualKeyCode: vk }, s);
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code, windowsVirtualKeyCode: vk }, s);
  };
  const typeText = async (text) => { await cdp.send('Input.insertText', { text }, s); await sleep(180); };
  const backspaces = async (n) => { for (let i = 0; i < n; i++) { await key('Backspace', 'Backspace', 8); await sleep(40); } await sleep(120); };
  const vaultOpen = () => ev(`document.querySelector('#hbVault').classList.contains('is-open')`);
  const searchVal = () => ev(`document.querySelector('#hbVaultSearch').value`);
  const pbOpen = () => ev(`(() => { const e = document.querySelector('#hbPresetBrowser'); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; })()`);
  const vaultSnap = () => ev(`(() => {
    const q = document.getElementById('hbVaultSearch').value;
    const words = q.trim().toLowerCase().split(/\\s+/).filter(Boolean);
    const hay = (p) => {
      const cat = (HB.CATEGORIES.filter((c) => c.id === p.cat)[0] || {}).label || '';
      return [p.name, p.sub, p.plate || '', p.homage || '', p.id.replace(/_/g, ' '), cat,
        p.kind === 'amp' ? 'amp head cab' : 'pedal stompbox'].concat(p.engines).join(' ').toLowerCase();
    };
    const chip = document.querySelector('#hbVaultCats [aria-selected="true"]');
    const catId = chip ? chip.dataset.cat : null;
    const shown = [...document.querySelectorAll('#hbVaultStrip .hb-vault-item')].map((b) => b.dataset.model);
    const expect = HB.PEDALS.filter((p) => (catId && catId !== 'all' ? p.cat === catId : true) && words.every((w) => hay(p).indexOf(w) >= 0)).map((p) => p.id);
    return { q, catId, shown, expect, nAll: HB.PEDALS.length, empty: (document.querySelector('#hbVaultStrip .hb-vault-empty') || {}).textContent || '' };
  })()`);
  const openVault = async () => {
    if (await vaultOpen()) return true;
    const b = (await elp('#hbVaultBtn'))[0];
    if (!b || !b.hitOk) return false;
    await click(b.cx, b.cy);
    await sleep(400);
    return vaultOpen();
  };
  const closeVault = async () => {
    if (!(await vaultOpen())) return true;
    const b = (await elp('#hbVaultClose'))[0];
    if (b && b.hitOk) await click(b.cx, b.cy);
    else await key('Escape', 'Escape', 27);
    for (let i = 0; i < 40 && (await vaultOpen()); i++) await sleep(50);
    return !(await vaultOpen());
  };

  await closeModShop();
  if (await pbOpen()) { await key('Escape', 'Escape', 27); await sleep(150); }

  /* ---------- Vault search ---------- */
  let filterOk = false, filterDet = 'Vault did not open';
  let clearOk = false, clearDet = 'search was not filtered';
  const opened = await openVault();
  const focus0 = await ev(`document.activeElement && document.activeElement.id`);
  if (opened) {
    const all = (await elp('#hbVaultCats [data-cat="all"]'))[0];
    if (all && all.hitOk) { await click(all.cx, all.cy); await sleep(150); }
    const box = (await elp('#hbVaultSearch'))[0];
    if (box && box.hitOk) await click(box.cx, box.cy);
    await sleep(60);
    await typeText('5150');
    const snap = await vaultSnap();
    const same = snap.shown.join('|') === snap.expect.join('|');
    filterOk = snap.q === '5150' && snap.catId === 'all' && same && snap.shown.length > 0 && snap.shown.length < snap.nAll
      && snap.shown.includes('peavey_5150') && snap.shown.includes('recto_dual') && !snap.empty;
    filterDet = `q="${snap.q}" cat=${snap.catId} shown ${snap.shown.length}/${snap.nAll} [${snap.shown.join(',')}] expect ${snap.expect.length} same=${same}${snap.empty ? ' empty="' + snap.empty + '"' : ''}`;
    await shot(`hypnoboard_${V}_vault_search_5150.png`, `Vault search "5150" @ ${V}`);
    await backspaces(4);
    const cleared = await vaultSnap();
    const full = cleared.shown.join('|') === cleared.expect.join('|');
    clearOk = cleared.q === '' && cleared.catId === 'all' && full && cleared.shown.length === cleared.nAll && !cleared.empty;
    clearDet = `after Backspace q="${cleared.q}" shown ${cleared.shown.length} expect ${cleared.expect.length} full=${full}`;
  }
  check(`${V} Vault search "5150" lists exactly the matching blocks`, opened && focus0 === 'hbVaultSearch' && filterOk,
    opened ? `focus=${focus0}; ${filterDet}` : 'Vault did not open from #hbVaultBtn');
  check(`${V} clearing the Vault search restores the full list`, clearOk, clearDet);

  let addOk = false, addDet = 'Vault search was not cleared';
  if (clearOk) {
    const box = (await elp('#hbVaultSearch'))[0];
    if (box && box.hitOk) await click(box.cx, box.cy);
    await typeText('azure');
    const snap = await vaultSnap();
    const same = snap.shown.join('|') === snap.expect.join('|');
    const before = await ev(`(() => { const st = window.HypnoBoard.getState();
      return { n: st.rows.flat().length, first: (document.querySelector('#hbVaultStrip .hb-vault-item:not(:disabled)') || {}).dataset ? document.querySelector('#hbVaultStrip .hb-vault-item:not(:disabled)').dataset.model : null }; })()`);
    const match = snap.q === 'azure' && snap.catId === 'all' && same && snap.shown.length > 0 && snap.shown.length < snap.nAll
      && snap.shown.includes('azure_sky') && snap.shown[0] === before.first;
    if (match) await key('Enter', 'Enter', 13);
    await sleep(400);
    const after = await ev(`(() => { const st = window.HypnoBoard.getState(), ids = st.rows.flat();
      return { n: ids.length, models: ids.map((id) => st.slots[id].model), q: document.getElementById('hbVaultSearch').value }; })()`);
    addOk = match && after.n === before.n + 1 && after.models.includes(before.first) && after.q === 'azure';
    addDet = `filter same=${same} shown [${snap.shown.join(',')}] first=${before.first}; pedals ${before.n} -> ${after.n} [${after.models.join(',')}] q="${after.q}"`;
    await shot(`hypnoboard_${V}_vault_search_azure.png`, `Vault search Enter added ${before.first || 'nothing'} @ ${V}`);
  }
  check(`${V} Vault search "azure" + Enter adds the first match`, addOk, addDet);

  const closed = await closeVault();
  const qClosed = await searchVal();
  const reopened = await openVault();
  const qRe = await searchVal();
  const focusRe = await ev(`document.activeElement && document.activeElement.id`);
  check(`${V} closing the Vault resets the search`, closed && qClosed === '' && reopened && qRe === '' && focusRe === 'hbVaultSearch',
    `closed=${closed} q="${qClosed}"; reopened=${reopened} q="${qRe}" focus=${focusRe}`);
  await closeVault();

  /* ---------- Patch cable styles ---------- */
  const CABLES = [
    ['tweed', 'Tweed Braided', (c) => c.cables > 0 && c.braid === c.cables && c.glow === 0 && c.coil === 0],
    ['stage', 'Stage Black', (c) => c.cables > 0 && c.braid === 0 && c.glow === 0 && c.coil === 0],
    ['neon', 'Neon Synth', (c) => c.cables > 0 && c.glow === c.cables && c.braid === 0 && c.coil === 0],
    ['coiled', 'Boutique Coiled', (c) => c.cables > 0 && c.coil === c.cables && c.braid === 0 && c.glow === 0],
  ];
  const cableSnap = () => ev(`(() => {
    const svg = document.querySelector('svg.hb-cables');
    const n = (sel) => svg ? svg.querySelectorAll(sel).length : 0;
    const app = document.getElementById('hbApp');
    let ls = null; try { ls = localStorage.getItem('hypnoboard.cable'); } catch (e) { ls = 'ERR'; }
    return {
      app: app ? app.dataset.cable : null, style: svg ? (svg.dataset.style || '') : null, ls,
      checked: [...document.querySelectorAll('#hbCableSw [data-cable]')].filter((b) => b.getAttribute('aria-checked') === 'true').map((b) => b.dataset.cable),
      cables: n('path.hb-cable'), braid: n('path.hb-cable-braid'), glow: n('path.hb-cable-glow'), coil: n('path.hb-cable-coil'),
      name: (document.getElementById('hbLooksName') || {}).textContent || ''
    };
  })()`);
  const openPB = async () => {
    if (await pbOpen()) return true;
    const b = (await elp('#hbPresetBtn'))[0];
    if (!b || !b.hitOk) return false;
    await click(b.cx, b.cy);
    await sleep(250);
    return pbOpen();
  };
  const applied = (id, label, sig, c) => c.app === id && c.style === id && c.ls === id && c.checked.length === 1 && c.checked[0] === id
    && sig(c) && c.name.indexOf(label) >= 0;
  for (const [id, label, sig] of CABLES) {
    let ok = false, kept = false, det = 'Preset Browser did not open';
    if (await openPB()) {
      await ev(`(() => { const e = document.querySelector('#hbPbLooks'); if (e) e.scrollIntoView({ block: 'nearest', inline: 'nearest' }); })()`);
      await sleep(80);
      const b = (await elp(`#hbCableSw [data-cable="${id}"]`))[0];
      if (b && b.hitOk) {
        await click(b.cx, b.cy);
        await sleep(220);
        const c1 = await cableSnap();
        ok = (await pbOpen()) && applied(id, label, sig, c1);
        det = `data-cable=${c1.app} data-style=${c1.style} saved=${c1.ls} aria=[${c1.checked}] cables=${c1.cables} braid=${c1.braid} glow=${c1.glow} coil=${c1.coil} name="${c1.name}"`;
        await shot(`hypnoboard_${V}_cable_${id}.png`, `Patch cables "${label}" @ ${V}`);
        const rl = await reload();
        let c2 = await cableSnap();
        for (let i = 0; i < 8 && !(c2.cables > 0 && c2.app === id); i++) { await sleep(100); c2 = await cableSnap(); }
        kept = rl && applied(id, label, sig, c2);
        det += ` -> reload data-cable=${c2.app} data-style=${c2.style} aria=[${c2.checked}] braid=${c2.braid} glow=${c2.glow} coil=${c2.coil}`;
      } else det = b ? `cable swatch covered by ${b.hitWhat}` : `#hbCableSw [data-cable="${id}"] missing`;
    }
    check(`${V} Patch Cable Style "${label}" updates the cable class and data-cable`, ok, det);
    check(`${V} Patch Cable Style "${label}" persists across reload`, kept, det);
  }
}

async function run() {
  if (!fs.existsSync(path.join(UI_DIR, 'index.html'))) {
    console.log(`FAIL: ${UI_DIR}/index.html missing`); console.log('UI: 0 passed, 1 failed'); process.exit(1);
  }
  if (!fs.existsSync(CHROME)) {
    console.log(`FAIL: Chrome not found at ${CHROME}`); console.log('UI: 0 passed, 1 failed'); process.exit(1);
  }
  fs.mkdirSync(SHOT_DIR, { recursive: true });
  const srv = await startServer();
  const port = srv.address().port;
  const chrome = await launchChrome();
  const cdp = new CDP(chrome.ws);
  await cdp.open();
  const shots = [];
  try {
    for (const vp of VIEWPORTS) {
      console.log(`\n=== Viewport ${vp.name} ===`);
      const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
      const { sessionId: s } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
      const errors = [];
      let loaded = false;
      let dragData = null;
      const onEv = (m) => {
        if (m.sessionId !== s) return;
        if (m.method === 'Runtime.exceptionThrown') {
          const d = m.params.exceptionDetails;
          errors.push(`exception: ${d.exception?.description || d.text} @${d.url || ''}:${d.lineNumber}`);
        } else if (m.method === 'Runtime.consoleAPICalled' && (m.params.type === 'error' || m.params.type === 'assert')) {
          errors.push(`console.${m.params.type}: ${m.params.args.map((a) => a.value ?? a.description ?? '').join(' ')}`);
        } else if (m.method === 'Log.entryAdded' && m.params.entry.level === 'error') {
          if (!/favicon\.ico/.test(m.params.entry.url || '')) errors.push(`log: ${m.params.entry.text} ${m.params.entry.url || ''}`);
        } else if (m.method === 'Page.loadEventFired') {
          loaded = true;
        } else if (m.method === 'Input.dragIntercepted') {
          dragData = m.params.data;
        }
      };
      cdp.on(onEv);
      await cdp.send('Runtime.enable', {}, s);
      await cdp.send('Log.enable', {}, s);
      await cdp.send('Page.enable', {}, s);
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: vp.w, height: vp.h, deviceScaleFactor: 2, mobile: false }, s);
      missing.length = 0;
      await cdp.send('Page.navigate', { url: `http://127.0.0.1:${port}/index.html` }, s);
      for (let i = 0; i < 100 && !loaded; i++) await sleep(50);
      check(`${vp.name} page load`, loaded, loaded ? 'load event fired' : 'no load event in 5s');
      await sleep(700); // fonts, first rAF frames, cable layout

      const ev = async (expr) => {
        const r = await cdp.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }, s);
        if (r.exceptionDetails) throw new Error(`evaluate failed: ${r.exceptionDetails.exception?.description || r.exceptionDetails.text}`);
        return r.result.value;
      };
      const probe = () => ev(`(${PAGE_PROBE.toString()})(${JSON.stringify(SEL)})`);
      const modProbe = () => ev(`(${MODSHOP_PROBE.toString()})(${JSON.stringify(SEL)})`);
      const shot = async (file, desc) => {
        const { data } = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false }, s);
        const p = path.join(SHOT_DIR, file);
        fs.writeFileSync(p, Buffer.from(data, 'base64'));
        shots.push(`Screenshot: ${p} | ${desc}`);
      };
      const mouse = (type, x, y, extra = {}) => cdp.send('Input.dispatchMouseEvent', { type, x, y, ...extra }, s);
      const closeModShop = async () => {
        await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 }, s);
        await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 }, s);
        await sleep(150);
        if ((await modProbe()).open) { await mouse('mousePressed', 4, 4, { button: 'left', clickCount: 1 }); await mouse('mouseReleased', 4, 4, { button: 'left', clickCount: 1 }); await sleep(150); }
      };

      // optional mock telemetry so meters/tuner render as in a live session
      await ev(`(() => { if (typeof window.__hbTelemetry === 'function') { for (let i = 0; i < 30; i++) window.__hbTelemetry({
        in: [0.42, 0.40], out: [0.55, 0.52], tuner: { hz: 110.0, note: 'A', cents: 2 }, latencyMs: 0, cpu: 3.1 }); return true; } return false; })()`);
      await sleep(150);

      const g = await probe();
      check(`${vp.name} pedals rendered`, g.pedals.length >= 2, `${g.pedals.length} [data-slot] pedals`);
      const rows = new Set(g.pedals.map((p) => Math.round(p.y / 20))).size;
      check(`${vp.name} two-row pedalboard`, rows >= 2, `${rows} distinct pedal rows`);
      const offscreen = g.pedals.filter((p) => p.x < -1 || p.y < -1 || p.x + p.w > vp.w + 1 || p.y + p.h > vp.h + 1);
      check(`${vp.name} pedals inside viewport`, offscreen.length === 0, offscreen.map((p) => `slot ${p.slot} @${Math.round(p.x)},${Math.round(p.y)} ${Math.round(p.w)}x${Math.round(p.h)}`).join('; ') || 'all inside');
      check(`${vp.name} zero clipped button/pill text`, g.clipped.length === 0, g.clipped.slice(0, 8).join('; ') || '0 clipped');
      check(`${vp.name} zero collapsed 0x0 SVGs`, g.svg0.length === 0, g.svg0.slice(0, 8).join('; ') || '0 collapsed');
      check(`${vp.name} zero sibling overlaps`, g.overlaps.length === 0, g.overlaps.slice(0, 8).join('; ') || '0 overlaps');
      check(`${vp.name} no page overflow`, g.overflow.sw <= g.overflow.iw + 2 && g.overflow.sh <= g.overflow.ih + 2,
        `scroll ${g.overflow.sw}x${g.overflow.sh} vs viewport ${g.overflow.iw}x${g.overflow.ih}`);
      check(`${vp.name} pedal controls hit-testable`, g.knobHits.length === 0, g.knobHits.slice(0, 8).join('; ') || 'all controls reachable');
      check(`${vp.name} SVG patch cables present`, g.cables.svgs >= 1 && g.cables.paths >= Math.max(1, g.pedals.length - 1) && g.cables.nonEmpty === g.cables.paths,
        `${g.cables.svgs} cable svg, ${g.cables.paths} paths, ${g.cables.nonEmpty} non-empty (pedals=${g.pedals.length})`);
      check(`${vp.name} cables follow signal order`, g.cables.missingFromTo === 0 && g.cables.missingPairs.length === 0,
        g.cables.missingFromTo ? `${g.cables.missingFromTo} path.hb-cable without data-from/data-to` : (g.cables.missingPairs.length ? `missing ${g.cables.missingPairs.join(',')}` : `chain ${g.cables.pairs}`));
      check(`${vp.name} cable endpoints land on their pedals`, g.cables.endpointMiss.length === 0, g.cables.endpointMiss.slice(0, 5).join('; ') || 'all endpoints within 48px of jacks');
      await shot(`hypnoboard_${vp.name}_board.png`, `HypnoBoard live pedalboard @ ${vp.name}`);

      // ---- drag-and-drop reorder via real mouse input ----
      if (g.pedals.length >= 3) {
        const order0 = g.pedals.map((p) => `${p.slot}:${p.pedal}`).join(',');
        const pedalOrder0 = g.pedals.map((p) => p.pedal).join(',');
        const a = g.pedals[0], b = g.pedals[2];
        const ax = a.x + a.w / 2, ay = a.y + Math.min(14, a.h / 6); // grab the pedal header, away from knobs
        const bx = b.x + b.w / 2 + 4, by = b.y + b.h / 2;
        await cdp.send('Input.setInterceptDrags', { enabled: true }, s);
        dragData = null;
        await mouse('mouseMoved', ax, ay);
        await mouse('mousePressed', ax, ay, { button: 'left', buttons: 1, clickCount: 1 });
        for (let i = 1; i <= 12; i++) {
          await mouse('mouseMoved', ax + (bx - ax) * i / 12, ay + (by - ay) * i / 12, { button: 'left', buttons: 1 });
          await sleep(16);
        }
        if (dragData) { // HTML5 drag-and-drop path
          await cdp.send('Input.dispatchDragEvent', { type: 'dragEnter', x: bx, y: by, data: dragData }, s);
          await cdp.send('Input.dispatchDragEvent', { type: 'dragOver', x: bx, y: by, data: dragData }, s);
          await cdp.send('Input.dispatchDragEvent', { type: 'drop', x: bx, y: by, data: dragData }, s);
        }
        await mouse('mouseReleased', bx, by, { button: 'left', buttons: 0, clickCount: 1 });
        await cdp.send('Input.setInterceptDrags', { enabled: false }, s);
        await sleep(450); // allow crossfade + cable redraw
        const g2 = await probe();
        const order1 = g2.pedals.map((p) => `${p.slot}:${p.pedal}`).join(',');
        const pedalOrder1 = g2.pedals.map((p) => p.pedal).join(',');
        check(`${vp.name} drag-and-drop reorder updates DOM`, order1 !== order0 && pedalOrder1 !== pedalOrder0,
          `${dragData ? 'HTML5 DnD' : 'pointer drag'}: [${pedalOrder0}] -> [${pedalOrder1}]`);
        check(`${vp.name} reorder re-patches cables`, g2.cables.pairs !== g.cables.pairs && g2.cables.missingFromTo === 0 && g2.cables.missingPairs.length === 0
          && g2.cables.endpointMiss.length === 0 && g2.cables.nonEmpty === g2.cables.paths && g2.cables.paths >= 1,
          `chain [${g.cables.pairs}] -> [${g2.cables.pairs}]${g2.cables.missingPairs.length ? ' missing ' + g2.cables.missingPairs.join(',') : ''}${g2.cables.endpointMiss.length ? ' endpoints off: ' + g2.cables.endpointMiss.slice(0, 3).join('; ') : ''}`);
        check(`${vp.name} post-reorder zero overlaps`, g2.overlaps.length === 0, g2.overlaps.slice(0, 5).join('; ') || '0 overlaps');
      } else {
        check(`${vp.name} drag-and-drop reorder updates DOM`, false, `need >=3 pedals, found ${g.pedals.length}`);
      }

      // ---- right-click Mod-Shop on first, last-of-row-1 and very last pedal ----
      const g3 = await probe();
      const byRow = [...g3.pedals].sort((p, q) => p.y - q.y || p.x - q.x);
      const row1y = byRow.length ? byRow[0].y : 0;
      const row1 = byRow.filter((p) => Math.abs(p.y - row1y) < 20);
      const targets = [];
      if (byRow.length) targets.push(['first', byRow[0]]);
      if (row1.length) targets.push(['row1-last', row1[row1.length - 1]]);
      if (byRow.length) targets.push(['last', byRow[byRow.length - 1]]);
      let shotDone = false;
      for (const [tag, p] of targets) {
        const x = p.x + p.w / 2, y = p.y + p.h * 0.75;
        await mouse('mouseMoved', x, y);
        await mouse('mousePressed', x, y, { button: 'right', buttons: 2, clickCount: 1 });
        await mouse('mouseReleased', x, y, { button: 'right', buttons: 0, clickCount: 1 });
        await sleep(300);
        const m = await modProbe();
        check(`${vp.name} right-click opens Mod-Shop (${tag}, slot ${p.slot})`, m.open, m.open ? `${Math.round(m.rect.w)}x${Math.round(m.rect.h)}, ${m.controls} controls` : 'no visible Mod-Shop card');
        if (m.open) {
          const inside = m.rect.l >= -0.5 && m.rect.t >= -0.5 && m.rect.r <= m.iw + 0.5 && m.rect.b <= m.ih + 0.5;
          check(`${vp.name} Mod-Shop inside viewport (${tag})`, inside,
            `card l=${Math.round(m.rect.l)} t=${Math.round(m.rect.t)} r=${Math.round(m.rect.r)} b=${Math.round(m.rect.b)} vs ${m.iw}x${m.ih}`);
          check(`${vp.name} Mod-Shop has deep controls (${tag})`, m.controls >= 3, `${m.controls} visible controls`);
          check(`${vp.name} Mod-Shop controls hit-testable (${tag})`, m.misses.length === 0, m.misses.slice(0, 6).join('; ') || 'all reachable');
          check(`${vp.name} Mod-Shop zero clipped text (${tag})`, m.clipped.length === 0 && !m.cardScrollOverflow,
            [...m.clipped.slice(0, 6), m.cardScrollOverflow ? 'card content overflows without scroll' : ''].filter(Boolean).join('; ') || '0 clipped');
          if (!shotDone || tag === 'last') {
            await shot(`hypnoboard_${vp.name}_modshop_${tag}.png`, `Right-click Mod-Shop card open on slot ${p.slot} (${p.pedal}) @ ${vp.name}`);
            shotDone = true;
          }
        }
        await closeModShop();
      }
      check(`${vp.name} Mod-Shop closes (Escape / outside click)`, !(await modProbe()).open, 'card dismissed');

      await iteration3Checks({ vp, ev, mouse, shot, probe, modProbe, closeModShop, cdp, s });
      await iteration4Checks({ vp, ev, mouse, shot, closeModShop, cdp, s });
      const reload = async () => { // real page reload; localStorage (deck finish, User presets) must survive it
        loaded = false;
        await cdp.send('Page.reload', { ignoreCache: true }, s);
        for (let i = 0; i < 100 && !loaded; i++) await sleep(50);
        await sleep(600);
        return loaded;
      };
      await iteration5Checks({ vp, ev, mouse, shot, closeModShop, cdp, s, reload });
      await iteration6Checks({ vp, ev, mouse, shot, probe, closeModShop, cdp, s, reload });
      await iteration7Checks({ vp, ev, mouse, shot, closeModShop, cdp, s, reload });

      check(`${vp.name} zero missing local assets`, missing.length === 0, missing.join(', ') || '0 missing');
      check(`${vp.name} zero JS console/page errors`, errors.length === 0, errors.slice(0, 6).join(' | ') || '0 errors');
      cdp.listeners = cdp.listeners.filter((l) => l !== onEv);
      await cdp.send('Target.closeTarget', { targetId });
    }
  } finally {
    cdp.close();
    chrome.proc.kill('SIGTERM');
    srv.close();
    await sleep(300);
    try { fs.rmSync(chrome.prof, { recursive: true, force: true }); } catch { /* ignore */ }
  }
  console.log('');
  shots.forEach((l) => console.log(l));
  if (failures.length) { console.log('\nFailures:'); failures.forEach((f) => console.log('  - ' + f)); }
  console.log(`\nUI: ${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}

run().catch((e) => { console.log(`FAIL: harness error: ${e.stack || e}`); console.log(`UI: ${passed} passed, ${failed + 1} failed`); process.exit(1); });
