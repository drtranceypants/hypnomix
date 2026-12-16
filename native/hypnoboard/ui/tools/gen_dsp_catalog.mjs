#!/usr/bin/env node
/*
 * HypnoBoard — generate ui/dsp-catalog.js from the DSP source of truth.
 *
 * Reads (never writes) native/hypnoboard/src/hb_pedals.h + hb_presets.h and
 * emits window.HB.DSP = { pedals, pedalPresets, boardPresets[, pickups] } so the UI's
 * knob order/labels/defaults, engine names and factory presets always match
 * the audio engine (front-panel knob k0..k4 == HB_SP_K1..K5).
 *
 * Usage:
 *   node native/hypnoboard/ui/tools/gen_dsp_catalog.mjs          # write ui/dsp-catalog.js
 *   node native/hypnoboard/ui/tools/gen_dsp_catalog.mjs --check  # exit 1 if out of date
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(HERE, '..', '..', 'src');
const OUT = path.resolve(HERE, '..', 'dsp-catalog.js');

const pedalsH = fs.readFileSync(path.join(SRC, 'hb_pedals.h'), 'utf8');
const presetsH = fs.readFileSync(path.join(SRC, 'hb_presets.h'), 'utf8');

const unC = (t) => t.replace(/\\u([0-9a-fA-F]{4})/g, (_, h) => String.fromCharCode(parseInt(h, 16))).replace(/\\(.)/g, '$1');
const strings = (s) => [...s.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((m) => unC(m[1]));
const floats = (s) => s.split(',').map((x) => x.trim()).filter(Boolean).map((x) => +parseFloat(x.replace(/f$/, '')).toFixed(4));
const block = (text, startRe) => {
  const m = startRe.exec(text);
  if (!m) throw new Error('block not found: ' + startRe);
  const end = text.indexOf('\n};', m.index);
  return text.slice(m.index + m[0].length, end);
};
const enumToId = (e) => e.toLowerCase();

/* ---- pedal defs ---- */
const defsTxt = block(pedalsH, /hb_pedal_defs\[[^\]]*\]\s*=\s*\{/);
const defRe = /\{"([a-z0-9_]+)",\s*"([^"]*)",\s*"([^"]*)",\s*"([a-z]+)",\s*(\d+),\s*\{([^}]*)\},\s*\{([^}]*)\},\s*(\d+),\s*\{([^}]*)\},\s*(\d+),\s*(\d+),\s*(\d+),/g;
const pedals = {};
const order = [];
for (const m of defsTxt.matchAll(defRe)) {
  const [, id, name, homage, category, nk, knobNames, knobDef, ne, engines, additive, usesOs, usesTempo] = m;
  if (id === 'empty') continue;
  const n = +nk, e = +ne;
  pedals[id] = {
    index: order.length + 1, name, homage, category,
    knobs: strings(knobNames).slice(0, n),
    defaults: floats(knobDef).slice(0, n),
    engines: strings(engines).slice(0, e),
    additive: +additive, usesOs: +usesOs, usesTempo: +usesTempo,
  };
  order.push(id);
}
if (!order.length) throw new Error('no pedal defs parsed from hb_pedals.h');

/* ---- per-pedal presets ---- */
const ppTxt = block(presetsH, /hb_pedal_presets\[\]\s*=\s*\{/);
const pedalPresets = {};
for (const m of ppTxt.matchAll(/\{HB_PEDAL_([A-Z0-9_]+),\s*"((?:[^"\\]|\\.)*)",\s*(\d+),\s*\{([^}]*)\}\}/g)) {
  const id = enumToId(m[1]);
  if (!pedals[id]) throw new Error('pedal preset for unknown pedal ' + m[1]);
  (pedalPresets[id] = pedalPresets[id] || []).push({ name: m[2], engine: +m[3], k: floats(m[4]) });
}

/* ---- board presets ---- */
const bpTxt = block(presetsH, /hb_board_presets\[\]\s*=\s*\{/);
/* {"name", "category", flow[, pickup], {slots…}} — pickup (0..10) is optional so
 * older hb_presets.h tables still parse. */
const heads = [...bpTxt.matchAll(/\{"((?:[^"\\]|\\.)*)",\s*"((?:[^"\\]|\\.)*)",\s*(\d+),(?:\s*(\d+)\s*,)?/g)];
const boardPresets = heads.map((h, i) => {
  const body = bpTxt.slice(h.index + h[0].length, i + 1 < heads.length ? heads[i + 1].index : bpTxt.length);
  const slots = [];
  /* P_ = on, PB = bypassed, PA = amp head with a trailing cab index (-1 = the amp's own cab),
   * PT / PAT = the same with a trailing Mod Shop output trim in dB (unity-gain leveling). */
  for (const s of body.matchAll(/(PAT|PA|PT|P_|PB)\(([A-Z0-9_]+),\s*(\d+),\s*([^)]*)\)|\bE_\b/g)) {
    if (!s[1]) { slots.push(null); continue; }
    const id = enumToId(s[2]);
    if (!pedals[id]) throw new Error('board preset uses unknown pedal ' + s[2]);
    const nums = floats(s[4]);
    const slot = { model: id, engine: +s[3], k: nums.slice(0, pedals[id].knobs.length), mix: 1, bypass: s[1] === 'PB' ? 1 : 0 };
    if ((s[1] === 'PA' || s[1] === 'PAT') && nums.length > 5 && nums[5] >= 0) slot.cab = nums[5];
    const trim = s[1] === 'PT' ? nums[5] : s[1] === 'PAT' ? nums[6] : 0;
    if (trim) slot.trim = trim;
    slots.push(slot);
  }
  if (slots.length !== 12) throw new Error(`board preset "${h[1]}" has ${slots.length} slots (expected 12)`);
  return { name: h[1], category: h[2], flow: +h[3] ? 'parallel' : 'serial', pickup: h[4] != null ? +h[4] : undefined, slots };
});

/* ---- optional pickup voicing names (hb_pickup_names[] in either header) ---- */
let pickups;
for (const txt of [pedalsH, presetsH]) {
  const m = /hb_pickup_names\[[^\]]*\]\s*=\s*\{([^}]*)\}/.exec(txt);
  if (m) { pickups = strings(m[1]); break; }
}

const kinds = Object.values(pedals).reduce((a, p) => { a[p.category] = (a[p.category] || 0) + 1; return a; }, {});
const data = pickups && pickups.length ? { order, pedals, pedalPresets, boardPresets, pickups } : { order, pedals, pedalPresets, boardPresets };
const out = '/* AUTO-GENERATED by ui/tools/gen_dsp_catalog.mjs from src/hb_pedals.h + src/hb_presets.h.\n' +
  ' * Do not edit by hand — re-run the generator whenever the DSP tables change. */\n' +
  'window.HB = window.HB || {};\nwindow.HB.DSP = ' + JSON.stringify(data, null, 1) + ';\n';

if (process.argv.includes('--check')) {
  const cur = fs.existsSync(OUT) ? fs.readFileSync(OUT, 'utf8') : '';
  if (cur !== out) { console.error('ui/dsp-catalog.js is out of date — run node native/hypnoboard/ui/tools/gen_dsp_catalog.mjs'); process.exit(1); }
  console.log(`dsp-catalog.js up to date (${order.length} blocks ${JSON.stringify(kinds)}, ${Object.values(pedalPresets).flat().length} pedal presets, ${boardPresets.length} board presets)`);
} else {
  fs.writeFileSync(OUT, out);
  console.log(`wrote ${OUT}: ${order.length} blocks ${JSON.stringify(kinds)}, ${Object.values(pedalPresets).flat().length} pedal presets, ${boardPresets.length} board presets`);
}
