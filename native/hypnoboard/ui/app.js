/* HypnoBoard — board state, deck layout, pointer drag-and-drop, SVG patch
 * cables, Pedal Vault, Mod-Shop card, rail controls and telemetry display.
 */
(function () {
  'use strict';
  const HB = window.HB;
  // in-place remove / insert in a row of pedal ids (the same as Array's own cut and insert, spelled out)
  function rowCut(row, i) { const rest = row.slice(i + 1); row.length = i; row.push(...rest); }
  function rowPut(row, i, v) { const rest = row.slice(i); row.length = i; row.push(v, ...rest); }
  const $ = function (s, r) { return (r || document).querySelector(s); };
  const $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  const clamp = function (v, a, b) { return v < a ? a : v > b ? b : v; };
  const esc = HB.esc;

  /* ------------------------------------------------------------------ */
  /* State                                                                */
  /* ------------------------------------------------------------------ */
  const LEVEL_MIN_DB = -24, LEVEL_MAX_DB = 12;
  const S = {
    preset: 0, presetName: '', flow: 'serial', quality: 'live', bypassAll: false, pickup: 0,
    mix: 1, level: (0 - LEVEL_MIN_DB) / (LEVEL_MAX_DB - LEVEL_MIN_DB),
    rows: [[], []], slots: {},
  };
  let boardPresets = HB.BOARD_PRESETS.slice();
  let pedalPresetNames = null; // host override: {model: [names]}
  let T = null, tDirty = false;  // latest telemetry
  let vaultCat = 'all', vaultRow = 0;
  let modShopSlot = -1;
  let drag = null;

  const el = {
    app: $('#hbApp'), stage: $('#hbStage'), wrap: $('#hbWrap'), deck: $('#hbDeck'),
    rows: [$('#hbRow0'), $('#hbRow1')], cables: $('#hbCables'),
    jacks: { in: $('#hbJackInA'), in_b: $('#hbJackInB'), out_a: $('#hbJackOutA'), out: $('#hbJackOutB') },
    vault: $('#hbVault'), vaultBtn: $('#hbVaultBtn'), vaultSearch: $('#hbVaultSearch'), vaultStrip: $('#hbVaultStrip'), vaultCats: $('#hbVaultCats'),
    ms: $('#hbModShop'), tip: $('#hbTip'), toast: $('#hbToast'),
    pb: $('#hbPresetBrowser'), pbList: $('#hbPbList'), pbTabs: $('#hbPbTabs'), pbSearch: $('#hbPresetSearch'), pickup: $('#hbPickupSelect'),
  };

  function order() { return S.rows[0].concat(S.rows[1]); }
  function slotCount() { return S.rows[0].length + S.rows[1].length; }
  function modelOf(id) { return HB.PEDAL_BY_ID[S.slots[id].model]; }
  function freeId() { for (let i = 0; i < HB.MAX_SLOTS; i++) if (!S.slots[i]) return i; return -1; }
  function findSlot(id) {
    for (let r = 0; r < 2; r++) { const i = S.rows[r].indexOf(id); if (i >= 0) return { row: r, index: i }; }
    return null;
  }

  function defaultDeep(model) {
    const d = {};
    model.deep.forEach(function (key) { d[key] = HB.deepDef(model, key).def; });
    return d;
  }

  function makeSlot(id, modelId, from) {
    const model = HB.PEDAL_BY_ID[modelId];
    const s = {
      id: id, model: modelId, bypass: false, solo: false, engine: 0,
      k: model.knobs.map(function (kn) { return kn.def; }),
      deep: defaultDeep(model), preset: -1,
    };
    if (from) {
      if (from.bypass != null) s.bypass = !!from.bypass;
      if (from.engine != null) s.engine = from.engine | 0;
      if (Array.isArray(from.k)) from.k.forEach(function (v, i) { if (i < s.k.length) s.k[i] = v; });
      if (from.deep) Object.assign(s.deep, from.deep);
      if (typeof from.mix === 'number' && 'mix' in s.deep) s.deep.mix = from.mix;
      /* Board presets give amp heads a speaker cab (PA(..., cab) in hb_presets.h → subdiv). */
      if (typeof from.cab === 'number' && from.cab >= 0 && 'subdiv' in s.deep) s.deep.subdiv = from.cab | 0;
      /* PT / PAT presets level each block with a Mod Shop output trim (dB). */
      if (typeof from.trim === 'number' && 'trim' in s.deep) s.deep.trim = from.trim;
      if (typeof from.preset === 'number') s.preset = from.preset;
      if (from.files && typeof from.files === 'object') s.files = Object.assign({}, from.files);
    }
    return s;
  }

  function snapshot() {
    return JSON.parse(JSON.stringify({
      preset: S.preset, presetName: S.presetName, flow: S.flow, quality: S.quality, bypassAll: S.bypassAll, pickup: S.pickup,
      mix: S.mix, level: S.level, rows: S.rows, slots: S.slots,
    }));
  }

  /* ------------------------------------------------------------------ */
  /* Rendering                                                            */
  /* ------------------------------------------------------------------ */
  const PLUS_SVG = '<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M8 2.5v11M2.5 8h11" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';

  function render() {
    const anySolo = order().some(function (id) { return S.slots[id].solo; });
    for (let r = 0; r < 2; r++) {
      const row = el.rows[r];
      row.textContent = '';
      S.rows[r].forEach(function (id, i) {
        const p = HB.renderPedal(S.slots[id]);
        p.dataset.row = String(r);
        p.dataset.index = String(i);
        if (anySolo && !S.slots[id].solo) p.classList.add('is-soloed-out');
        if (S.slots[id].hold) p.classList.add('is-inf');
        if (id === modShopSlot) p.classList.add('is-editing');
        row.appendChild(p);
      });
      if (S.rows[r].length < HB.MAX_PER_ROW && slotCount() < HB.MAX_SLOTS) {
        const add = document.createElement('button');
        add.type = 'button';
        add.className = 'hb-add-slot';
        add.dataset.row = String(r);
        add.setAttribute('aria-label', 'Add pedal to Row ' + (r + 1));
        add.innerHTML = PLUS_SVG + '<span>ADD PEDAL</span>';
        row.appendChild(add);
      }
    }
    syncRail();
    layout();
    if (typeof applyLoopClasses === 'function') applyLoopClasses();
  }

  function syncIndices() {
    for (let r = 0; r < 2; r++) {
      $$('.hb-pedal', el.rows[r]).forEach(function (p, i) { p.dataset.row = String(r); p.dataset.index = String(i); });
    }
  }

  function rowUnits(r) {
    const ids = S.rows[r];
    let u = 2 * 2.4;
    ids.forEach(function (id) { u += modelOf(id).units * 10; });
    u += Math.max(0, ids.length - 1) * 2.6;
    if (ids.length < HB.MAX_PER_ROW) u += (ids.length ? 2.6 : 0) + 6.4;
    return u;
  }

  let em = 12;
  function layout() {
    const W = el.stage.clientWidth, H = el.stage.clientHeight;
    if (!W || !H) return;
    if (!drag) {
      const base = 2 * 3.6 + 2 * 2.4 + 60 + 5 * 2.6;
      const need = Math.max(base, 7.2 + rowUnits(0), 7.2 + rowUnits(1));
      em = clamp(Math.min(W / need, H / 32.9), 6, 20);
      el.wrap.style.fontSize = em.toFixed(3) + 'px';
    }
    positionJacks();
    drawCables();
  }

  const JACK_FRAC = 0.27;
  function rel(node) {
    const w = el.wrap.getBoundingClientRect(), r = node.getBoundingClientRect();
    return { l: r.left - w.left, t: r.top - w.top, r: r.right - w.left, b: r.bottom - w.top, w: r.width, h: r.height };
  }
  function rowJackY(r) {
    const rr = rel(el.rows[r]);
    return rr.t + (rr.h - 13 * em) / 2 + 13 * em * JACK_FRAC;
  }
  function positionJacks() {
    const y0 = rowJackY(0), y1 = rowJackY(1);
    const holeOff = 0.5 * em + 0.8 * em; // padding-top + hole radius
    el.jacks.in.style.top = (y0 - holeOff) + 'px';
    el.jacks.out_a.style.top = (y0 - holeOff) + 'px';
    el.jacks.in_b.style.top = (y1 - holeOff) + 'px';
    el.jacks.out.style.top = (y1 - holeOff) + 'px';
  }

  /* ------------------------------------------------------------------ */
  /* Patch cables                                                         */
  /* ------------------------------------------------------------------ */
  const CABLE_COLORS = [
    { c: '#1d1d20', braid: false }, { c: '#c8323a', braid: true }, { c: '#2f6bd8', braid: true },
    { c: '#d9a43a', braid: true }, { c: '#7c3fd2', braid: true }, { c: '#1f9a6c', braid: false },
    { c: '#dc5aa6', braid: true }, { c: '#cfd3da', braid: false }, { c: '#ef7d2a', braid: true },
  ];

  /* Nodes in signal order, read from the DOM so drags re-patch live. */
  function domRowIds(r) {
    const out = [];
    Array.prototype.forEach.call(el.rows[r].children, function (c) {
      if (c.classList.contains('hb-drop-slot')) out.push({ id: drag ? drag.id : -1, node: c });
      else if (c.classList.contains('hb-pedal') && !c.classList.contains('is-dragging')) out.push({ id: +c.dataset.slot, node: c });
    });
    return out;
  }

  function pedalEnd(n, role, vdir) {
    const r = rel(n.node);
    const out = role === 'from';
    const dx = out ? 1 : -1;
    const edge = out ? r.r : r.l;
    const y = r.t + r.h * JACK_FRAC;
    const px = edge + dx * 0.47 * em;
    return { kind: 'side', edge: edge, y: y, dx: dx, vdir: vdir, x0: px, y0: y + vdir * 1.05 * em, dir: [0, vdir], id: n.id };
  }
  function jackEnd(key) {
    const hole = el.jacks[key].querySelector('.hb-jack-hole');
    const r = rel(hole);
    const cx = r.l + r.w / 2, cy = r.t + r.h / 2;
    const dx = key === 'in' || key === 'in_b' ? 1 : -1;
    return { kind: 'jack', cx: cx, cy: cy, dx: dx, x0: cx + dx * 1.05 * em, y0: cy, dir: [dx, 0], id: key };
  }

  function roundedPolyline(pts, rad) {
    const p = [pts[0]];
    for (let i = 1; i < pts.length; i++) {
      const a = p[p.length - 1], b = pts[i];
      if (Math.abs(a[0] - b[0]) > 0.5 || Math.abs(a[1] - b[1]) > 0.5) p.push(b);
    }
    let d = 'M' + p[0][0].toFixed(1) + ' ' + p[0][1].toFixed(1);
    for (let i = 1; i < p.length - 1; i++) {
      const a = p[i - 1], b = p[i], c = p[i + 1];
      const l1 = Math.hypot(b[0] - a[0], b[1] - a[1]), l2 = Math.hypot(c[0] - b[0], c[1] - b[1]);
      const r = Math.min(rad, l1 / 2, l2 / 2);
      const p1 = [b[0] + (a[0] - b[0]) / l1 * r, b[1] + (a[1] - b[1]) / l1 * r];
      const p2 = [b[0] + (c[0] - b[0]) / l2 * r, b[1] + (c[1] - b[1]) / l2 * r];
      d += 'L' + p1[0].toFixed(1) + ' ' + p1[1].toFixed(1) + 'Q' + b[0].toFixed(1) + ' ' + b[1].toFixed(1) + ' ' + p2[0].toFixed(1) + ' ' + p2[1].toFixed(1);
    }
    const z = p[p.length - 1];
    return d + 'L' + z[0].toFixed(1) + ' ' + z[1].toFixed(1);
  }

  function cablePath(a, b, sameRow, gutterY, lowY) {
    if (sameRow) {
      const dist = Math.hypot(b.x0 - a.x0, b.y0 - a.y0);
      if (dist > 9 * em && lowY != null) {
        /* Long run (last pedal → OUT across empty rail): tuck the cable along
         * the lower velcro edge so it never crosses the Add Pedal ghost slot. */
        const sa = [a.x0 + a.dir[0] * 0.7 * em, a.y0 + a.dir[1] * 0.7 * em];
        const sb = [b.x0 + b.dir[0] * 1.2 * em, b.y0 + b.dir[1] * 1.2 * em];
        return roundedPolyline([[a.x0, a.y0], sa, [sa[0], lowY], [sb[0], lowY], sb, [b.x0, b.y0]], 1.3 * em);
      }
      const L = clamp(1.5 * em + dist * 0.1, 1.2 * em, 4.8 * em);
      const c1 = [a.x0 + a.dir[0] * L, a.y0 + a.dir[1] * L + (a.dir[0] ? L * 0.6 : 0)];
      const c2 = [b.x0 + b.dir[0] * L, b.y0 + b.dir[1] * L + (b.dir[0] ? L * 0.6 : 0)];
      return 'M' + a.x0.toFixed(1) + ' ' + a.y0.toFixed(1) + 'C' + c1[0].toFixed(1) + ' ' + c1[1].toFixed(1) + ' ' +
        c2[0].toFixed(1) + ' ' + c2[1].toFixed(1) + ' ' + b.x0.toFixed(1) + ' ' + b.y0.toFixed(1);
    }
    const stub = 0.7 * em;
    const sa = [a.x0 + a.dir[0] * stub, a.y0 + a.dir[1] * stub];
    const sb = [b.x0 + b.dir[0] * stub, b.y0 + b.dir[1] * stub];
    return roundedPolyline([[a.x0, a.y0], sa, [sa[0], gutterY], [sb[0], gutterY], sb, [b.x0, b.y0]], 1.1 * em);
  }

  function plugSVG(e) {
    if (e.kind === 'jack') {
      const bx = e.dx > 0 ? e.cx + 0.35 * em : e.cx - 0.35 * em - 0.75 * em;
      return '<rect class="hb-plug-boot" x="' + bx.toFixed(1) + '" y="' + (e.cy - 0.26 * em).toFixed(1) + '" width="' + (0.75 * em).toFixed(1) + '" height="' + (0.52 * em).toFixed(1) + '" rx="' + (0.12 * em).toFixed(1) + '"/>' +
        '<circle class="hb-plug-body" cx="' + e.cx.toFixed(1) + '" cy="' + e.cy.toFixed(1) + '" r="' + (0.62 * em).toFixed(1) + '" fill="url(#hbPlugGold)"/>' +
        '<circle cx="' + e.cx.toFixed(1) + '" cy="' + e.cy.toFixed(1) + '" r="' + (0.3 * em).toFixed(1) + '" fill="rgba(0,0,0,.35)"/>';
    }
    const bw = 0.95 * em, bh = 1.12 * em;
    const x0 = e.dx > 0 ? e.edge - 0.05 * em : e.edge - bw + 0.05 * em;
    const y0 = e.y - bh / 2;
    const bootH = 0.5 * em, bootW = 0.52 * em;
    const by = e.vdir > 0 ? y0 + bh - 0.06 * em : y0 - bootH + 0.06 * em;
    const cx = e.edge + e.dx * 0.47 * em;
    return '<rect class="hb-plug-boot" x="' + (cx - bootW / 2).toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + bootW.toFixed(1) + '" height="' + bootH.toFixed(1) + '" rx="' + (0.14 * em).toFixed(1) + '"/>' +
      '<rect class="hb-plug-body" x="' + x0.toFixed(1) + '" y="' + y0.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + bh.toFixed(1) + '" rx="' + (0.26 * em).toFixed(1) + '" fill="url(#hbPlugMetal)"/>' +
      '<line class="hb-plug-line" x1="' + (x0 + 0.15 * em).toFixed(1) + '" y1="' + (e.y).toFixed(1) + '" x2="' + (x0 + bw - 0.15 * em).toFixed(1) + '" y2="' + (e.y).toFixed(1) + '"/>';
  }

  /* Patch cable style (HB.CABLES; per viewer, UI only). 'tweed' keeps the classic mixed palette. */
  let cableStyle = HB.CABLES[0];
  function hashColor(id) {
    const s = String(id);
    let h = 7;
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    if (typeof id === 'number' && S.slots[id]) {
      const m = S.slots[id].model;
      for (let i = 0; i < m.length; i++) h = (h * 33 + m.charCodeAt(i)) >>> 0;
    }
    if (cableStyle.id === 'tweed') return { c: CABLE_COLORS[h % CABLE_COLORS.length].c, braid: true };
    return { c: cableStyle.colors[h % cableStyle.colors.length], braid: !!cableStyle.braid };
  }

  let lastConnections = [];
  function drawCables() {
    const svg = el.cables;
    const W = el.wrap.clientWidth, H = el.wrap.clientHeight;
    svg.setAttribute('width', String(W));
    svg.setAttribute('height', String(H));
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    const g = rel(el.deck.querySelector('.hb-gutter'));
    const gutterY = g.t + g.h / 2;
    const r0 = domRowIds(0), r1 = domRowIds(1);
    const chains = [];
    if (S.flow === 'parallel') {
      chains.push({ nodes: [{ jack: 'in', row: 0 }].concat(r0.map(function (n) { return Object.assign({ row: 0 }, n); }), [{ jack: 'out_a', row: 0 }]) });
      chains.push({ nodes: [{ jack: 'in_b', row: 1 }].concat(r1.map(function (n) { return Object.assign({ row: 1 }, n); }), [{ jack: 'out', row: 1 }]) });
    } else {
      chains.push({ nodes: [{ jack: 'in', row: 0 }].concat(
        r0.map(function (n) { return Object.assign({ row: 0 }, n); }),
        r1.map(function (n) { return Object.assign({ row: 1 }, n); }),
        [{ jack: 'out', row: 1 }]) });
    }
    const used = {};
    const conns = [];
    chains.forEach(function (ch) {
      for (let i = 0; i < ch.nodes.length - 1; i++) {
        const a = ch.nodes[i], b = ch.nodes[i + 1];
        const sameRow = a.row === b.row;
        const ea = a.jack ? jackEnd(a.jack) : pedalEnd(a, 'from', 1);
        const eb = b.jack ? jackEnd(b.jack) : pedalEnd(b, 'to', sameRow ? 1 : -1);
        if (a.jack) used[a.jack] = 1;
        if (b.jack) used[b.jack] = 1;
        const rr = rel(el.rows[a.row]);
        conns.push({ a: ea, b: eb, d: cablePath(ea, eb, sameRow, gutterY, rr.t + rr.h - 1.25 * em), from: ea.id, to: eb.id });
      }
    });
    const cs = cableStyle;
    const sw = (cs.id === 'stage' ? 0.46 : 0.42) * em, dash = 0.3 * em, gap = 1.9 * em;
    let shadows = '', bodies = '', plugs = '';
    conns.forEach(function (c) {
      const col = hashColor(c.from);
      shadows += '<path class="hb-cable-shadow" d="' + c.d + '" stroke-width="' + (sw * 1.15).toFixed(1) + '" transform="translate(' + (0.14 * em).toFixed(1) + ' ' + (0.34 * em).toFixed(1) + ')" filter="url(#hbCableShadow)"/>';
      if (cs.glow) bodies += '<path class="hb-cable-glow" d="' + c.d + '" stroke="' + col.c + '" stroke-width="' + (sw * 2.6).toFixed(1) + '"/>';
      bodies += '<path class="hb-cable" data-from="' + c.from + '" data-to="' + c.to + '" d="' + c.d + '" stroke="' + col.c + '" stroke-width="' + sw.toFixed(1) + '"/>';
      if (col.braid) bodies += '<path class="hb-cable-braid" d="' + c.d + '" stroke-width="' + (sw * 0.8).toFixed(1) + '" stroke-dasharray="' + (0.11 * em).toFixed(1) + ' ' + (0.13 * em).toFixed(1) + '"/>';
      if (cs.coil) {
        bodies += '<path class="hb-cable-coil" d="' + c.d + '" stroke-width="' + (sw * 1.32).toFixed(1) + '" stroke-dasharray="' + (0.07 * em).toFixed(1) + ' ' + (0.17 * em).toFixed(1) + '"/>' +
          '<path class="hb-cable-coil-hl" d="' + c.d + '" stroke-width="' + (sw * 1.1).toFixed(1) + '" stroke-dasharray="' + (0.05 * em).toFixed(1) + ' ' + (0.19 * em).toFixed(1) + '" stroke-dashoffset="' + (-0.09 * em).toFixed(1) + '"/>';
      }
      bodies += '<path class="hb-cable-hl" d="' + c.d + '" stroke-width="' + (sw * 0.28).toFixed(1) + '" transform="translate(' + (-0.05 * em).toFixed(1) + ' ' + (-0.08 * em).toFixed(1) + ')"/>';
      bodies += '<path class="hb-cable-flow" d="' + c.d + '" stroke-width="' + (sw * 0.34).toFixed(1) + '" stroke-dasharray="' + dash.toFixed(1) + ' ' + gap.toFixed(1) + '">' +
        '<animate attributeName="stroke-dashoffset" from="0" to="' + (-(dash + gap)).toFixed(1) + '" dur="0.9s" repeatCount="indefinite"/></path>';
      plugs += plugSVG(c.a) + plugSVG(c.b);
    });
    svg.innerHTML = '<g class="hb-cable-shadows">' + shadows + '</g><g>' + bodies + '</g><g class="hb-plugs">' + plugs + '</g>';
    svg.classList.toggle('is-bypassed', S.bypassAll);
    svg.dataset.style = cs.id;
    Object.keys(el.jacks).forEach(function (k) { el.jacks[k].classList.toggle('is-used', !!used[k]); });
    lastConnections = conns.map(function (c) { return { from: c.from, to: c.to }; });
  }

  let cableLoopUntil = 0, cableLoopOn = false;
  function animateCables(ms) {
    cableLoopUntil = Math.max(cableLoopUntil, performance.now() + (ms || 320));
    if (cableLoopOn) return;
    cableLoopOn = true;
    (function tick() {
      drawCables();
      if (drag || performance.now() < cableLoopUntil) requestAnimationFrame(tick);
      else cableLoopOn = false;
    })();
  }

  /* ------------------------------------------------------------------ */
  /* Board mutations (each mirrors one bridge message)                    */
  /* ------------------------------------------------------------------ */
  function sendOrder() { HB.bridge.send('reorderSlots', { rows: S.rows.map(function (r) { return r.slice(); }) }); }

  function loadBoardPreset(i, send) {
    const p = boardPresets[i];
    if (!p) return;
    S.preset = i;
    S.presetName = p.name;
    if (p.slots) {
      /* Slot id == preset slot index (0..5 Row 1, 6..11 Row 2), matching the DSP's identity order. */
      S.slots = {};
      S.rows = [[], []];
      p.slots.forEach(function (ps, si) {
        if (!ps || !HB.PEDAL_BY_ID[ps.model] || si >= HB.MAX_SLOTS) return;
        S.slots[si] = makeSlot(si, ps.model, ps);
        S.rows[si < HB.MAX_PER_ROW ? 0 : 1].push(si);
      });
    }
    if (p.flow) S.flow = p.flow;
    if (typeof p.pickup === 'number') S.pickup = p.pickup;
    S.bypassAll = false;
    closeModShop();
    if (send !== false) HB.bridge.send('loadBoardPreset', { index: i });
    if (!el.pb.hidden) renderPresetBrowser();
    render();
  }

  function addPedal(modelId, row) {
    if (!HB.PEDAL_BY_ID[modelId]) return -1;
    if (slotCount() >= HB.MAX_SLOTS) { toast('Board is full — 12 pedals max'); return -1; }
    if (row == null) row = S.rows[0].length < HB.MAX_PER_ROW ? 0 : 1;
    if (S.rows[row].length >= HB.MAX_PER_ROW) row = 1 - row;
    if (S.rows[row].length >= HB.MAX_PER_ROW) { toast('Both rows are full'); return -1; }
    const id = freeId();
    S.slots[id] = makeSlot(id, modelId);
    S.rows[row].push(id);
    HB.bridge.send('addPedal', { model: modelId, slot: id, row: row, index: S.rows[row].length - 1 });
    render();
    const pe = el.deck.querySelector('.hb-pedal[data-slot="' + id + '"]');
    if (pe) pe.classList.add('is-new');
    toast('Added ' + HB.PEDAL_BY_ID[modelId].name + ' to Row ' + (row + 1));
    return id;
  }

  function removePedal(id) {
    const at = findSlot(id);
    if (!at) return;
    const name = modelOf(id).name;
    rowCut(S.rows[at.row], at.index);
    delete S.slots[id];
    if (modShopSlot === id) closeModShop();
    HB.bridge.send('removePedal', { slot: id });
    render();
    toast('Removed ' + name);
  }

  function duplicatePedal(id) {
    const at = findSlot(id);
    if (!at) return -1;
    if (slotCount() >= HB.MAX_SLOTS) { toast('Board is full — 12 pedals max'); return -1; }
    let row = at.row, index = at.index + 1;
    if (S.rows[row].length >= HB.MAX_PER_ROW) { row = 1 - row; index = S.rows[row].length; }
    if (S.rows[row].length >= HB.MAX_PER_ROW) { toast('Both rows are full'); return -1; }
    const nid = freeId();
    S.slots[nid] = makeSlot(nid, S.slots[id].model, S.slots[id]);
    rowPut(S.rows[row], index, nid);
    HB.bridge.send('duplicatePedal', { slot: id, newSlot: nid, row: row, index: index });
    render();
    const pe = el.deck.querySelector('.hb-pedal[data-slot="' + nid + '"]');
    if (pe) pe.classList.add('is-new');
    return nid;
  }

  function movePedal(fromRow, fromIdx, toRow, toIdx) {
    const id = S.rows[fromRow] && S.rows[fromRow][fromIdx];
    if (id == null) return false;
    if (toRow !== fromRow && S.rows[toRow].length >= HB.MAX_PER_ROW) return false;
    rowCut(S.rows[fromRow], fromIdx);
    toIdx = clamp(toIdx, 0, S.rows[toRow].length);
    rowPut(S.rows[toRow], toIdx, id);
    sendOrder();
    render();
    return true;
  }

  function setBypass(id, on) {
    const s = S.slots[id];
    if (!s) return;
    s.bypass = on;
    const p = el.deck.querySelector('.hb-pedal[data-slot="' + id + '"]');
    if (p) {
      p.classList.toggle('is-on', !on);
      const fs = p.querySelector('.hb-fs[data-action="bypass"]');
      if (fs) fs.setAttribute('aria-pressed', String(!on));
    }
    HB.bridge.send('setSlotBypass', { slot: id, bypass: on });
    if (modShopSlot === id) refreshModShopActions();
  }

  function setSolo(id, on) {
    const s = S.slots[id];
    if (!s) return;
    s.solo = on;
    HB.bridge.send('setSlotSolo', { slot: id, solo: on });
    const anySolo = order().some(function (x) { return S.slots[x].solo; });
    $$('.hb-pedal[data-slot]', el.deck).forEach(function (p) {
      p.classList.toggle('is-soloed-out', anySolo && !S.slots[+p.dataset.slot].solo);
    });
    if (modShopSlot === id) refreshModShopActions();
  }

  function setKnob(id, ki, v, send) {
    const s = S.slots[id];
    if (!s) return;
    v = clamp(v, 0, 1);
    s.k[ki] = v;
    s.preset = -1;
    const p = el.deck.querySelector('.hb-pedal[data-slot="' + id + '"]');
    const kEl = p && p.querySelector('[data-ki="' + ki + '"]');
    if (kEl) HB.setKnobVisual(kEl, v);
    const m = modelOf(id);
    if ((m.rate && m.rate.ki === ki) || m.meter === ki || m.glow === ki || (m.pulse && m.pulse.ki === ki) || m.slide === ki) syncExtras(id);
    if (send !== false) HB.bridge.send('setSlotParam', { slot: id, param: 'k' + ki, value: +v.toFixed(4) });
  }

  /* Re-sync the live face extras (rotor, 7-segment, vibe lamp, NAM screen) on the deck and the Mod-Shop thumb. */
  function syncExtras(id) {
    const s = S.slots[id];
    if (!s) return;
    const p = el.deck.querySelector('.hb-pedal[data-slot="' + id + '"]');
    if (p) HB.syncPedalExtras(p, s);
    if (modShopSlot === id) {
      const th = el.ms.querySelector('.hb-ms-thumb .hb-pedal');
      if (th) HB.syncPedalExtras(th, s);
    }
  }

  function setEngine(id, e) {
    const s = S.slots[id];
    if (!s) return;
    s.engine = e;
    HB.bridge.send('setSlotEngine', { slot: id, engine: e });
    syncExtras(id);
    if (modShopSlot === id) $$('[data-engine]', el.ms).forEach(function (x) { x.setAttribute('aria-checked', String(+x.dataset.engine === e)); });
  }

  function setDeep(id, key, v) {
    const s = S.slots[id];
    if (!s) return;
    s.deep[key] = v;
    HB.bridge.send('setSlotParam', { slot: id, param: key, value: typeof v === 'boolean' ? (v ? 1 : 0) : v });
  }

  function loadPedalPreset(id, idx) {
    const s = S.slots[id];
    if (!s) return;
    const m = modelOf(id);
    const p = m.presets[idx];
    if (p) {
      s.engine = p.engine;
      p.k.forEach(function (v, i) { if (i < s.k.length) s.k[i] = v; });
      if (p.deep) Object.assign(s.deep, p.deep);
    }
    s.preset = idx;
    HB.bridge.send('loadPedalPreset', { slot: id, index: idx });
    const pe = el.deck.querySelector('.hb-pedal[data-slot="' + id + '"]');
    if (pe) $$('[data-ki]', pe).forEach(function (kEl) { HB.setKnobVisual(kEl, s.k[+kEl.dataset.ki]); });
    syncExtras(id);
  }

  /* Expression pedal (CC#11). -1 means Release (follow the hardware pedal / sit idle).
   * Incoming telemetry.expr repaints the Mod-Shop slider unless the user is dragging it. */
  const exprUi = { v: 0, rel: true, midi: false };
  let exprDrag = false;
  function paintExpr() {
    const row = el.ms.querySelector('[data-expr]');
    if (!row) return;
    const n = exprUi.rel ? 0 : exprUi.v;
    row.style.setProperty('--x', (n * 100).toFixed(1) + '%');
    row.classList.toggle('is-released', exprUi.rel);
    row.setAttribute('aria-valuenow', exprUi.rel ? '-1' : String(Math.round(n * 100)));
    const read = row.querySelector('.hb-expr-read');
    if (read) read.textContent = exprUi.rel ? 'REL' : Math.round(n * 100) + '%';
    const cc = el.ms.querySelector('[data-expr-cc]');
    if (cc) cc.classList.toggle('is-live', exprUi.midi && !exprUi.rel);
  }
  function setExpression(value) {
    const rel = !(value >= 0);
    if (rel) { exprUi.rel = true; exprUi.midi = false; }
    else { exprUi.rel = false; exprUi.v = clamp(+value, 0, 1); exprUi.midi = false; }
    HB.bridge.send('setGlobal', { key: 'expression', value: rel ? -1 : +exprUi.v.toFixed(4) });
    paintExpr();
  }

  function setGlobal(key, value) {
    if (key === 'expression') { setExpression(value); return; }
    S[key] = value;
    const payload = { key: key, value: value };
    if (key === 'level') payload.db = +levelDb(value).toFixed(2);
    HB.bridge.send('setGlobal', payload);
    syncRail();
    if (key === 'flow' || key === 'bypassAll') drawCables();
  }

  /* ------------------------------------------------------------------ */
  /* Knob / fader interaction (pedal faces)                               */
  /* ------------------------------------------------------------------ */
  function knobTarget(kEl) {
    const p = kEl.closest('.hb-pedal');
    return { id: +p.dataset.slot, ki: +kEl.dataset.ki };
  }
  /* Floating value pill: sits just above the control (below it when there is no room),
   * clamped inside the window, never under the pointer's own knob. */
  let tipT = 0;
  function showTip(anchor, label, value, fine, accent) {
    clearTimeout(tipT);
    if (value == null) { value = label; label = ''; }
    el.tip.innerHTML = (label ? '<span class="hb-tip-l">' + esc(label) + '</span>' : '') + '<b>' + esc(value) + '</b>' +
      (fine ? '<i class="hb-tip-fine">FINE</i>' : '');
    el.tip.style.setProperty('--accent', accent || '#c77dff');
    el.tip.hidden = false;
    const r = (anchor.querySelector('svg') || anchor).getBoundingClientRect();
    const tw = el.tip.offsetWidth, th = el.tip.offsetHeight, M = 4;
    const x = clamp(r.left + r.width / 2, tw / 2 + M, window.innerWidth - tw / 2 - M);
    let top = r.top - 6 - th;
    if (top < M) top = r.bottom + 6;
    el.tip.style.left = Math.round(x) + 'px';
    el.tip.style.top = Math.round(clamp(top, M, window.innerHeight - th - M)) + 'px';
  }
  function hideTip(delay) {
    clearTimeout(tipT);
    if (delay) tipT = setTimeout(function () { el.tip.hidden = true; }, delay);
    else el.tip.hidden = true;
  }
  function knobTip(kEl, id, ki, fine) {
    const m = modelOf(id), kn = m.knobs[ki];
    showTip(kEl, kn.label, HB.fmtKnob(kn, S.slots[id].k[ki]), fine, m.led);
  }

  /* Smooth value glide (double-click reset): eased over ~170 ms, exact target on the last frame. */
  const glides = {};
  function glide(key, from, to, apply, done) {
    cancelAnimationFrame(glides[key] || 0);
    const t0 = performance.now(), dur = 170;
    if (Math.abs(to - from) < 1e-4) { apply(to); if (done) done(); return; }
    (function step() {
      const p = Math.min(1, (performance.now() - t0) / dur);
      if (p >= 1) { delete glides[key]; apply(to); if (done) done(); return; }
      apply(from + (to - from) * (1 - Math.pow(1 - p, 3)));
      glides[key] = requestAnimationFrame(step);
    })();
  }

  /* Vertical drag: 160 px per full turn, Shift = 4x finer (640 px). Relative, so
   * pressing or releasing Shift mid-drag never makes the value jump. */
  function bindValueDrag(e, target, get, set, onEnd) {
    e.preventDefault();
    e.stopPropagation();
    let lastY = e.clientY, v = get();
    target.classList.add('is-active');
    try { target.setPointerCapture(e.pointerId); } catch (err) { /* synthetic */ }
    function mv(ev) {
      const fine = !!ev.shiftKey;
      v = clamp(v + (lastY - ev.clientY) / (fine ? 640 : 160), 0, 1);
      lastY = ev.clientY;
      set(v, fine);
    }
    function up() {
      target.classList.remove('is-active');
      target.removeEventListener('pointermove', mv);
      target.removeEventListener('pointerup', up);
      target.removeEventListener('pointercancel', up);
      if (onEnd) onEnd();
    }
    target.addEventListener('pointermove', mv);
    target.addEventListener('pointerup', up);
    target.addEventListener('pointercancel', up);
  }

  el.deck.addEventListener('pointerdown', function (e) {
    if (e.button !== 0) return;
    const kEl = e.target.closest('.hb-knob,.hb-fader');
    if (kEl) {
      const t = knobTarget(kEl);
      cancelAnimationFrame(glides['k' + t.id + '.' + t.ki] || 0);
      HB.bridge.send('paramBegin', { slot: t.id, param: 'k' + t.ki });
      knobTip(kEl, t.id, t.ki, e.shiftKey);
      bindValueDrag(e, kEl, function () { return S.slots[t.id].k[t.ki]; }, function (v, fine) {
        setKnob(t.id, t.ki, v);
        knobTip(kEl, t.id, t.ki, fine);
      }, function () { hideTip(); HB.bridge.send('paramEnd', { slot: t.id, param: 'k' + t.ki }); });
      return;
    }
    const fs = e.target.closest('.hb-fs');
    if (fs && fs.dataset.action === 'hold') {
      const id = +fs.closest('.hb-pedal').dataset.slot;
      fs.classList.add('is-pressed');
      fs.closest('.hb-pedal').classList.add('is-holding');
      HB.bridge.send('pedalAction', { slot: id, action: 'hold', on: true, value: 1 });
      const release = function () {
        fs.classList.remove('is-pressed');
        const p = fs.closest('.hb-pedal');
        if (p) p.classList.remove('is-holding');
        HB.bridge.send('pedalAction', { slot: id, action: 'hold', on: false, value: 0 });
        window.removeEventListener('pointerup', release);
        window.removeEventListener('pointercancel', release);
      };
      window.addEventListener('pointerup', release);
      window.addEventListener('pointercancel', release);
      return;
    }
    if (e.target.closest('.hb-fs,[data-action],.hb-wrench,.hb-add-slot')) return;
    const p = e.target.closest('.hb-pedal');
    if (p) beginPointerDrag(e, p);
  });

  /* Double-click a knob or fader: glide back to its default (one automation gesture). */
  el.deck.addEventListener('dblclick', function (e) {
    const kEl = e.target.closest('.hb-knob,.hb-fader');
    if (!kEl) return;
    const t = knobTarget(kEl), def = modelOf(t.id).knobs[t.ki].def;
    HB.bridge.send('paramBegin', { slot: t.id, param: 'k' + t.ki });
    glide('k' + t.id + '.' + t.ki, S.slots[t.id].k[t.ki], def, function (v) {
      if (!S.slots[t.id]) return;
      setKnob(t.id, t.ki, v);
      if (kEl.isConnected) knobTip(kEl, t.id, t.ki);
    }, function () {
      HB.bridge.send('paramEnd', { slot: t.id, param: 'k' + t.ki });
      hideTip(650);
    });
  });

  el.deck.addEventListener('wheel', function (e) {
    const kEl = e.target.closest('.hb-knob,.hb-fader');
    if (!kEl) return;
    e.preventDefault();
    const t = knobTarget(kEl);
    const step = (e.shiftKey ? 0.002 : 0.01) * (e.deltaY > 0 ? -1 : 1) * Math.min(4, Math.max(1, Math.abs(e.deltaY) / 20));
    setKnob(t.id, t.ki, S.slots[t.id].k[t.ki] + step);
    knobTip(kEl, t.id, t.ki, e.shiftKey);
    hideTip(650);
  }, { passive: false });

  el.deck.addEventListener('keydown', function (e) {
    const kEl = e.target.closest && e.target.closest('.hb-knob,.hb-fader');
    if (!kEl) return;
    const map = { ArrowUp: 0.02, ArrowRight: 0.02, ArrowDown: -0.02, ArrowLeft: -0.02, PageUp: 0.1, PageDown: -0.1 };
    if (!(e.key in map) && e.key !== 'Home' && e.key !== 'End') return;
    e.preventDefault();
    const t = knobTarget(kEl);
    const v = e.key === 'Home' ? 0 : e.key === 'End' ? 1 : S.slots[t.id].k[t.ki] + map[e.key] * (e.shiftKey ? 0.25 : 1);
    setKnob(t.id, t.ki, v);
    knobTip(kEl, t.id, t.ki, e.shiftKey);
    hideTip(650);
  });

  let lastTap = {};
  el.deck.addEventListener('click', function (e) {
    const add = e.target.closest('.hb-add-slot');
    if (add) { openVault(+add.dataset.row); return; }
    const wr = e.target.closest('.hb-wrench');
    if (wr) { openModShop(+wr.closest('.hb-pedal').dataset.slot); return; }
    const fs = e.target.closest('.hb-fs,[data-action]');
    if (!fs || !el.deck.contains(fs)) return;
    const p = fs.closest('.hb-pedal');
    if (!p || p.classList.contains('is-static')) return;
    const id = +p.dataset.slot;
    const action = fs.dataset.action;
    if (action === 'bypass') setBypass(id, !S.slots[id].bypass);
    else if (action === 'tap') {
      const now = performance.now(), prev = lastTap[id];
      lastTap[id] = now;
      p.classList.add('tap-blink');
      setTimeout(function () { p.classList.remove('tap-blink'); }, 110);
      const payload = { slot: id, action: 'tap' };
      if (prev && now - prev < 2000) {
        payload.intervalMs = Math.round(now - prev);
        showTip(fs, 'TAP', Math.round(60000 / (now - prev)) + ' BPM', false, modelOf(id).led);
        hideTip(800);
      }
      HB.bridge.send('pedalAction', payload);
    } else if (action === 'loop_rec' || action === 'loop_play') {
      /* One-shot looper commands (HB_LCMD_*); LED state follows telemetry.loop when
       * a host is attached, else a local REC → PLAY → STOP state machine. */
      HB.bridge.send('pedalAction', { slot: id, action: action });
      if (!HB.bridge.native) {
        const st = loopState.owner === id ? loopState.state : 'stop';
        let next;
        if (action === 'loop_rec') next = st === 'rec' ? 'play' : (st === 'play' ? 'dub' : st === 'dub' ? 'play' : 'rec');
        else next = st === 'play' || st === 'dub' ? 'stop' : 'play';
        setLoopState({ state: next, owner: id });
      }
    } else if (action === 'infinite') {
      /* Freeze / infinite hold (latching) — DSP 'hold' on time pedals. */
      const on = !p.classList.contains('is-inf');
      p.classList.toggle('is-inf', on);
      HB.bridge.send('pedalAction', { slot: id, action: 'hold', on: on, value: on ? 1 : 0 });
    } else if (action === 'engine_next') {
      /* Face selectors: Whammy Shift interval badge, Psyche Vibe CHO/VIB switch. */
      const m = modelOf(id), n = Math.max(1, Math.min(m.cycle || m.engines.length, m.engines.length));
      setEngine(id, m.deco === 'duoled' ? HB.boostToggle(m, S.slots[id].engine | 0) : ((S.slots[id].engine | 0) + 1) % n);
      S.slots[id].preset = -1;
      toast(m.name + ': ' + m.engines[S.slots[id].engine]);
    } else if (action === 'engine_set') {
      /* Dimension Rack mode pushbuttons: pick an engine directly. */
      const m = modelOf(id), e = clamp(+fs.dataset.mode | 0, 0, m.engines.length - 1);
      if ((S.slots[id].engine | 0) !== e) { setEngine(id, e); S.slots[id].preset = -1; }
      toast(m.name + ': ' + m.engines[e]);
    } else if (action === 'rotor') {
      /* Leslie Spin 122 Slow/Fast: the Speed knob jumps 0 ↔ 1; the DSP ramps the rotors. */
      const m = modelOf(id), ki = m.rate ? m.rate.ki : 0, fast = S.slots[id].k[ki] < 0.5;
      setKnob(id, ki, fast ? 1 : 0);
      if (modShopSlot === id) { const kt = el.ms.querySelector('.hb-trim[data-knob-trim="' + ki + '"]'); if (kt) updateKnobTrim(kt, id); }
      toast('Rotor ' + (fast ? 'FAST (tremolo)' : 'SLOW (chorale)'));
    }
  });

  let loopState = { state: 'stop', owner: -1 };
  function setLoopState(ls) {
    if (!ls) return;
    if (ls.state === loopState.state && ls.owner === loopState.owner) return;
    loopState = { state: ls.state, owner: ls.owner };
    applyLoopClasses();
  }
  function applyLoopClasses() {
    $$('.hb-pedal.loop-rec, .hb-pedal.loop-play', el.deck).forEach(function (x) { x.classList.remove('loop-rec', 'loop-play'); });
    const p = el.deck.querySelector('.hb-pedal[data-slot="' + loopState.owner + '"]');
    if (!p) return;
    if (loopState.state === 'rec' || loopState.state === 'dub') p.classList.add('loop-rec');
    else if (loopState.state === 'play') p.classList.add('loop-play');
  }

  el.deck.addEventListener('contextmenu', function (e) {
    const p = e.target.closest('.hb-pedal');
    if (!p || p.classList.contains('is-static')) return;
    e.preventDefault();
    openModShop(+p.dataset.slot);
  });

  /* ------------------------------------------------------------------ */
  /* Pointer drag-and-drop with FLIP animation                            */
  /* ------------------------------------------------------------------ */
  function beginPointerDrag(e, p) {
    const pending = { el: p, id: +p.dataset.slot, sx: e.clientX, sy: e.clientY, pointerId: e.pointerId };
    function mv(ev) {
      if (!drag) {
        if (Math.hypot(ev.clientX - pending.sx, ev.clientY - pending.sy) < 4) return;
        startDrag(pending, ev);
      }
      moveDrag(ev);
    }
    function up() {
      window.removeEventListener('pointermove', mv);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
      if (drag) endDrag();
    }
    window.addEventListener('pointermove', mv);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
  }

  function startDrag(pd, ev) {
    const p = pd.el;
    const r = p.getBoundingClientRect();
    const at = findSlot(pd.id);
    closeModShop();
    closePresetBrowser();
    const ph = document.createElement('div');
    ph.className = 'hb-drop-slot';
    ph.style.setProperty('--w', String(modelOf(pd.id).units));
    p.parentNode.insertBefore(ph, p);
    drag = { el: p, id: pd.id, ph: ph, offX: ev.clientX - r.left, offY: ev.clientY - r.top,
      fromRow: at.row, fromIdx: at.index, row: at.row, idx: at.index, w: r.width, h: r.height };
    p.classList.add('is-dragging');
    el.deck.classList.add('is-dragging-any');
    p.style.left = r.left + 'px';
    p.style.top = r.top + 'px';
    p.style.width = r.width + 'px';
    document.body.style.cursor = 'grabbing';
    animateCables();
  }

  function flip(mutate) {
    const els = $$('.hb-pedal:not(.is-dragging), .hb-drop-slot, .hb-add-slot', el.deck);
    const before = els.map(function (x) { return x.getBoundingClientRect(); });
    mutate();
    els.forEach(function (x, i) {
      const a = x.getBoundingClientRect(), b = before[i];
      const dx = b.left - a.left, dy = b.top - a.top;
      if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) {
        x.style.transition = 'none';
        x.style.transform = 'translate(' + dx + 'px,' + dy + 'px)';
      }
    });
    void el.deck.offsetWidth;
    requestAnimationFrame(function () {
      els.forEach(function (x) { x.style.transition = ''; x.style.transform = ''; });
    });
    animateCables(360);
  }

  function placePlaceholder(row, idx) {
    const rowEl = el.rows[row];
    const peds = $$('.hb-pedal:not(.is-dragging)', rowEl);
    const before = peds[idx] || rowEl.querySelector('.hb-add-slot');
    if (before) rowEl.insertBefore(drag.ph, before);
    else rowEl.appendChild(drag.ph);
  }

  function moveDrag(ev) {
    const d = drag;
    d.el.style.left = (ev.clientX - d.offX) + 'px';
    d.el.style.top = (ev.clientY - d.offY) + 'px';
    const r0 = el.rows[0].getBoundingClientRect(), r1 = el.rows[1].getBoundingClientRect();
    const row = Math.abs(ev.clientY - (r0.top + r0.height / 2)) <= Math.abs(ev.clientY - (r1.top + r1.height / 2)) ? 0 : 1;
    const peds = $$('.hb-pedal:not(.is-dragging)', el.rows[row]);
    let idx = 0;
    peds.forEach(function (p) {
      const pr = p.getBoundingClientRect();
      if (ev.clientX > pr.left + pr.width / 2) idx++;
    });
    if (row !== d.fromRow && peds.length >= HB.MAX_PER_ROW) {
      if (!el.rows[row].classList.contains('is-full-flash')) {
        el.rows[row].classList.add('is-full-flash');
        setTimeout(function () { el.rows[row].classList.remove('is-full-flash'); }, 500);
        toast('Row ' + (row + 1) + ' is full (6 pedals)');
      }
      return;
    }
    if (row === d.row && idx === d.idx) return;
    d.row = row;
    d.idx = idx;
    flip(function () { placePlaceholder(row, idx); });
  }

  function endDrag(cancel) {
    const d = drag;
    if (!d) return;
    if (cancel && (d.row !== d.fromRow || d.idx !== d.fromIdx)) {
      d.row = d.fromRow; d.idx = d.fromIdx;
      flip(function () { placePlaceholder(d.fromRow, d.fromIdx); });
    }
    const t = d.ph.getBoundingClientRect();
    d.el.classList.add('is-dropping');
    d.el.style.left = t.left + 'px';
    d.el.style.top = t.top + 'px';
    document.body.style.cursor = '';
    setTimeout(function () {
      d.ph.parentNode.insertBefore(d.el, d.ph);
      d.ph.remove();
      d.el.classList.remove('is-dragging', 'is-dropping');
      el.deck.classList.remove('is-dragging-any');
      d.el.style.left = d.el.style.top = d.el.style.width = '';
      drag = null;
      const rows = [0, 1].map(function (r) { return $$('.hb-pedal', el.rows[r]).map(function (p) { return +p.dataset.slot; }); });
      const changed = JSON.stringify(rows) !== JSON.stringify(S.rows);
      S.rows = rows;
      if (changed) sendOrder();
      render();
      animateCables(200);
      if (pendingHostState) { const st = pendingHostState; pendingHostState = null; applyHostState(st); }
    }, 190);
  }

  /* ------------------------------------------------------------------ */
  /* Mod-Shop card                                                        */
  /* ------------------------------------------------------------------ */
  const ACT_ICONS = {
    bypass: '<svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 1v4.5M3.2 3a4.2 4.2 0 1 0 5.6 0" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>',
    solo: '<svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 4.5h2l3-2.5v8L4 7.5H2z" fill="currentColor"/><path d="M9 4a3 3 0 0 1 0 4" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>',
    dup: '<svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><rect x="1.5" y="3.5" width="6" height="7" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M4.5 1.5h5a1 1 0 0 1 1 1v6" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>',
    move: '<svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 1.5v9M3 7.5l3 3 3-3M3 4.5l3-3 3 3" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    remove: '<svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 3.5h7M5 3.5V2h2v1.5M3.5 3.5l.5 7h4l.5-7" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    close: '<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 2l6 6M8 2 2 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>',
  };

  function deepControlHTML(model, key, v) {
    const def = HB.deepDef(model, key);
    if (def.type === 'choice') {
      const vals = def.values || def.options.map(function (_, i) { return i; });
      const cur = HB.choiceIndex(def, v);
      return '<div class="hb-mseg" role="radiogroup" aria-label="' + esc(def.label) + '">' + def.options.map(function (o, i) {
        return '<button type="button" role="radio" data-deep="' + key + '" data-val="' + vals[i] + '" aria-checked="' + (cur === i) + '">' + esc(o) + '</button>';
      }).join('') + '</div>';
    }
    if (def.type === 'toggle') {
      return '<button type="button" class="hb-switch" role="switch" data-deep-toggle="' + key + '" aria-checked="' + !!v + '" aria-label="' + esc(def.label) + '"></button>';
    }
    return '<div class="hb-trim" data-deep-range="' + key + '" role="slider" tabindex="0" aria-label="' + esc(def.label) + '" aria-valuemin="' + def.min + '" aria-valuemax="' + def.max + '" aria-valuenow="' + v + '">' +
      '<div class="ks-trim">' + HB.knobSVG('trim') + '</div><span class="hb-trim-val">' + esc(HB.fmtDeep(def, v)) + '</span></div>';
  }

  /* Speaker-cab illustration for the amp Mod-Shop (index = HB.CABS). */
  function cabSVG(i) {
    const spk = function (cx, cy, r) {
      return '<circle class="cv-spk" cx="' + cx + '" cy="' + cy + '" r="' + r + '"/><circle class="cv-cap" cx="' + cx + '" cy="' + cy + '" r="' + (r * 0.3).toFixed(1) + '"/>';
    };
    let body = '';
    switch (i) {
      case 0: body = spk(31, 20, 13); break;
      case 1: body = spk(19, 20, 10.5) + spk(43, 20, 10.5); break;
      case 2: case 3: body = spk(21, 12.5, 7.5) + spk(41, 12.5, 7.5) + spk(21, 28, 7.5) + spk(41, 28, 7.5); break;
      case 4: for (let r = 0; r < 4; r++) for (let c = 0; c < 2; c++) body += spk(24 + c * 14, 6.4 + r * 9.1, 4.1); break;
      case 5: body = spk(31, 20, 15); break;
      default: return '<svg viewBox="0 0 62 40" aria-hidden="true"><rect class="cv-di" x="4" y="4" width="54" height="32" rx="4"/><text class="cv-di-t" x="31" y="20">DI</text></svg>';
    }
    return '<svg viewBox="0 0 62 40" aria-hidden="true"><rect class="cv-box" x="1" y="1" width="60" height="38" rx="4"/><rect class="cv-grille" x="4" y="3.5" width="54" height="33" rx="2"/>' + body + '</svg>';
  }

  function cabSectionHTML(m, v) {
    const def = HB.deepDef(m, 'subdiv');
    const cur = HB.choiceIndex(def, v);
    return '<div class="hb-ms-sec hb-ms-cab" data-cab="' + cur + '"><span class="hb-ms-h">Speaker Cabinet</span><div class="hb-cab-row">' +
      '<span class="hb-cabviz">' + cabSVG(cur) + '</span>' +
      '<div class="hb-pills hb-cab-pills" role="radiogroup" aria-label="Speaker Cabinet">' + def.options.map(function (o, i) {
        return '<button type="button" class="hb-epill" role="radio" data-deep="subdiv" data-val="' + def.values[i] + '" aria-checked="' + (cur === i) + '">' + esc(o) + '</button>';
      }).join('') + '</div></div></div>';
  }

  /* NAM Neural Rig loaders: Load .nam Model / Load .wav Cab IR with a filename badge. */
  const FILE_ICON = '<svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true"><path d="M1.5 3.2V9.6c0 .5.4.9.9.9h7.2c.5 0 .9-.4.9-.9V4.6c0-.5-.4-.9-.9-.9H6L4.8 2.3H2.4c-.5 0-.9.4-.9.9z" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/><path d="M6 5.2v3.4M4.4 7 6 8.6 7.6 7" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const filePending = {};
  function filesSectionHTML(id, m) {
    const s = S.slots[id], files = s.files || {};
    const title = m.files.indexOf('nam') >= 0 ? 'Neural Model &amp; Cab IR' : 'Cab Impulse Response (.wav)';
    return '<div class="hb-ms-sec hb-ms-files"><span class="hb-ms-h">' + title + '</span>' +
      m.files.map(function (kind) {
        const fk = HB.FILE_KINDS[kind] || { label: kind, button: 'Load ' + kind, empty: 'Nothing loaded' };
        const name = files[kind], pend = filePending[id + ':' + kind];
        const text = pend ? 'Waiting for the file browser\u2026' : (name ? HB.shortFile(name, 30) : fk.empty);
        return '<div class="hb-file-row" data-kind="' + kind + '">' +
          '<button type="button" class="hb-btn hb-file-btn" data-pick="' + kind + '" title="' + esc(fk.button) + '">' + FILE_ICON + '<span>' + esc(fk.button) + '</span></button>' +
          '<span class="hb-file-badge' + (name ? ' is-loaded' : '') + (pend ? ' is-pending' : '') + '" title="' + esc(name || fk.empty) + '">' +
            '<i class="hb-file-dot" aria-hidden="true"></i><span class="hb-file-name">' + esc(text) + '</span></span>' +
          (name ? '<button type="button" class="hb-btn hb-icon-btn hb-file-clear" data-unload="' + kind + '" aria-label="Unload ' + esc(fk.label) + '" title="Unload ' + esc(fk.label) + '">' + ACT_ICONS.close + '</button>' : '') +
        '</div>';
      }).join('') + '</div>';
  }

  function exprSectionHTML() {
    const rel = exprUi.rel, n = rel ? 0 : exprUi.v;
    const pct = rel ? 'REL' : Math.round(n * 100) + '%';
    return '<div class="hb-ms-sec hb-ms-expr"><span class="hb-ms-h">Expression Pedal · CC#11</span><div class="hb-expr-row">' +
      '<div class="hb-expr' + (rel ? ' is-released' : '') + '" data-expr role="slider" tabindex="0" aria-label="Expression Pedal CC#11" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + (rel ? -1 : Math.round(n * 100)) + '" style="--x:' + (n * 100).toFixed(1) + '%">' +
        '<span class="hb-expr-track"><i class="hb-expr-fill"></i></span><b class="hb-expr-read">' + pct + '</b></div>' +
      '<span class="hb-expr-cc' + (exprUi.midi && !rel ? ' is-live' : '') + '" data-expr-cc><i></i>CC#11</span>' +
      '<button type="button" class="hb-act" data-expr-release>Release</button></div></div>';
  }

  function modShopHTML(id) {
    const s = S.slots[id], m = modelOf(id), at = findSlot(id);
    const isAmp = m.kind === 'amp';
    const gridKeys = isAmp ? m.deep.filter(function (k) { return k !== 'subdiv'; }) : m.deep;
    const names = (pedalPresetNames && pedalPresetNames[m.id]) || m.presets.map(function (p) { return p.name; });
    return '' +
      '<div class="hb-ms-head">' +
        '<div class="hb-ms-thumb" aria-hidden="true"></div>' +
        '<div class="hb-ms-titles"><span class="hb-ms-title" id="hbMsTitle">' + esc(m.name) + '</span>' +
        '<span class="hb-ms-sub"><b>MOD-SHOP</b> · Row ' + (at.row + 1) + ', Slot ' + (at.index + 1) + ' · ' + esc(HB.CATEGORIES.filter(function (c) { return c.id === m.cat; })[0].label) + '</span></div>' +
        '<button type="button" class="hb-btn hb-icon-btn hb-ms-close" data-act="close" aria-label="Close Mod-Shop">' + ACT_ICONS.close + '</button>' +
      '</div>' +
      '<div class="hb-ms-body">' +
        (m.expr ? exprSectionHTML() : '') +
        (m.files.length ? filesSectionHTML(id, m) : (isAmp && m.deep.indexOf('subdiv') >= 0 ? cabSectionHTML(m, s.deep.subdiv) : '')) +
        '<div class="hb-ms-col">' +
          '<div class="hb-ms-sec"><span class="hb-ms-h">' + (isAmp ? 'Amp Circuit / Voice' : 'Circuit / Engine') + '</span><div class="hb-pills" role="radiogroup" aria-label="Engine">' +
            m.engines.map(function (e, i) { return '<button type="button" class="hb-epill" role="radio" data-engine="' + i + '" aria-checked="' + (s.engine === i) + '">' + esc(e) + '</button>'; }).join('') +
          '</div></div>' +
          (names.length ? '<div class="hb-ms-sec"><span class="hb-ms-h">' + (isAmp ? 'Amp Presets' : 'Pedal Presets') + '</span><div class="hb-pills">' +
            names.map(function (n, i) { return '<button type="button" class="hb-ppill" data-preset="' + i + '" aria-pressed="' + (s.preset === i) + '">' + esc(n) + '</button>'; }).join('') +
          '</div></div>' : '') +
          (m.hidden.length ? '<div class="hb-ms-sec"><span class="hb-ms-h">Internal Trimpots</span><div class="hb-deep">' +
            m.hidden.map(function (ki) {
              return '<span class="hb-deep-label">' + esc(m.knobs[ki].label) + '</span><div class="hb-deep-ctl">' +
                '<div class="hb-trim" data-knob-trim="' + ki + '" role="slider" tabindex="0" aria-label="' + esc(m.name + ' ' + m.knobs[ki].label) + '" aria-valuemin="0" aria-valuemax="100">' +
                '<div class="ks-trim">' + HB.knobSVG('trim') + '</div><span class="hb-trim-val"></span></div></div>';
            }).join('') + '</div></div>' : '') +
        '</div>' +
        '<div class="hb-ms-col">' +
          '<div class="hb-ms-sec"><span class="hb-ms-h">' + (isAmp ? 'Mic, Room &amp; Power Amp' : 'Trimpots &amp; Switches') + '</span><div class="hb-deep">' +
            gridKeys.map(function (key) {
              return '<span class="hb-deep-label">' + esc(HB.deepDef(m, key).label) + '</span><div class="hb-deep-ctl">' + deepControlHTML(m, key, s.deep[key]) + '</div>';
            }).join('') +
          '</div></div>' +
        '</div>' +
      '</div>' +
      '<div class="hb-ms-actions">' +
        '<button type="button" class="hb-act" data-act="bypass" aria-pressed="' + s.bypass + '">' + ACT_ICONS.bypass + '<span>Bypass</span></button>' +
        '<button type="button" class="hb-act" data-act="solo" aria-pressed="' + s.solo + '">' + ACT_ICONS.solo + '<span>Solo</span></button>' +
        '<button type="button" class="hb-act" data-act="dup">' + ACT_ICONS.dup + '<span>Duplicate</span></button>' +
        '<button type="button" class="hb-act" data-act="move">' + ACT_ICONS.move + '<span>Move to Row ' + (at.row === 0 ? 2 : 1) + '</span></button>' +
        '<button type="button" class="hb-act hb-act-danger" data-act="remove">' + ACT_ICONS.remove + '<span>Remove</span></button>' +
      '</div>';
  }

  function openModShop(id) {
    if (!S.slots[id]) return false;
    closePresetBrowser();
    modShopSlot = id;
    const m = modelOf(id);
    const card = el.ms;
    card.style.setProperty('--accent', m.led);
    card.innerHTML = modShopHTML(id);
    const thumb = HB.renderPedal(S.slots[id], { static: true });
    card.querySelector('.hb-ms-thumb').appendChild(thumb);
    $$('.hb-trim[data-deep-range]', card).forEach(function (t) { updateTrim(t, S.slots[id].deep[t.dataset.deepRange]); });
    $$('.hb-trim[data-knob-trim]', card).forEach(function (t) { updateKnobTrim(t, id); });
    card.hidden = false;
    $$('.hb-pedal.is-editing', el.deck).forEach(function (p) { p.classList.remove('is-editing'); });
    const pe = el.deck.querySelector('.hb-pedal[data-slot="' + id + '"]');
    if (pe) pe.classList.add('is-editing');
    positionModShop(pe);
    return true;
  }

  function positionModShop(anchor) {
    const card = el.ms;
    const vw = window.innerWidth, vh = window.innerHeight, M = 8;
    card.style.left = M + 'px';
    card.style.top = M + 'px';
    const cw = card.offsetWidth, ch = card.offsetHeight;
    let left, top;
    if (anchor) {
      const r = anchor.getBoundingClientRect();
      left = r.right + 12;
      if (left + cw > vw - M) left = r.left - 12 - cw;
      if (left < M) left = (r.left + r.right) / 2 - cw / 2;
      top = r.top - 4;
    } else {
      left = (vw - cw) / 2; top = (vh - ch) / 2;
    }
    left = clamp(left, M, Math.max(M, vw - cw - M));
    top = clamp(top, M, Math.max(M, vh - ch - M));
    card.style.left = Math.round(left) + 'px';
    card.style.top = Math.round(top) + 'px';
  }

  function closeModShop() {
    if (modShopSlot < 0 && el.ms.hidden) return;
    modShopSlot = -1;
    el.ms.hidden = true;
    el.ms.innerHTML = '';
    $$('.hb-pedal.is-editing', el.deck).forEach(function (p) { p.classList.remove('is-editing'); });
  }

  function refreshModShopActions() {
    if (modShopSlot < 0) return;
    const s = S.slots[modShopSlot];
    const b = el.ms.querySelector('[data-act="bypass"]'), so = el.ms.querySelector('[data-act="solo"]');
    if (b) b.setAttribute('aria-pressed', String(s.bypass));
    if (so) so.setAttribute('aria-pressed', String(s.solo));
  }

  function updateTrim(t, v) {
    const def = HB.deepDef(modelOf(modShopSlot), t.dataset.deepRange);
    HB.setKnobVisual(t, (v - def.min) / (def.max - def.min));
    t.setAttribute('aria-valuenow', String(v));
    t.querySelector('.hb-trim-val').textContent = HB.fmtDeep(def, v);
  }

  function updateKnobTrim(t, id) {
    const ki = +t.dataset.knobTrim, kn = modelOf(id).knobs[ki], v = S.slots[id].k[ki];
    HB.setKnobVisual(t, v);
    t.querySelector('.hb-trim-val').textContent = HB.fmtKnob(kn, v);
  }

  el.ms.addEventListener('click', function (e) {
    const id = modShopSlot;
    if (id < 0) return;
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.exprRelease != null) { setExpression(-1); return; }
    if (b.dataset.pick) {
      pickFile(id, b.dataset.pick);
    } else if (b.dataset.unload) {
      HB.bridge.send('clearFile', { slot: id, kind: b.dataset.unload });
      applyFile({ slot: id, kind: b.dataset.unload, name: '', ok: true });
    } else if (b.dataset.engine != null) {
      setEngine(id, +b.dataset.engine);
    } else if (b.dataset.preset != null) {
      loadPedalPreset(id, +b.dataset.preset);
      openModShop(id);
    } else if (b.dataset.deep) {
      setDeep(id, b.dataset.deep, +b.dataset.val);
      $$('[data-deep="' + b.dataset.deep + '"]', el.ms).forEach(function (x) { x.setAttribute('aria-checked', String(x === b)); });
      const cab = b.dataset.deep === 'subdiv' && b.closest('.hb-ms-cab');
      if (cab) {
        const ci = HB.choiceIndex(HB.deepDef(modelOf(id), 'subdiv'), +b.dataset.val);
        cab.dataset.cab = String(ci);
        cab.querySelector('.hb-cabviz').innerHTML = cabSVG(ci);
      }
    } else if (b.dataset.deepToggle) {
      const on = b.getAttribute('aria-checked') !== 'true';
      setDeep(id, b.dataset.deepToggle, on ? 1 : 0);
      b.setAttribute('aria-checked', String(on));
    } else if (b.dataset.act) {
      const at = findSlot(id);
      switch (b.dataset.act) {
        case 'close': closeModShop(); break;
        case 'bypass': setBypass(id, !S.slots[id].bypass); break;
        case 'solo': setSolo(id, !S.slots[id].solo); break;
        case 'dup': { const n = duplicatePedal(id); if (n >= 0) openModShop(n); break; }
        case 'move': {
          const to = 1 - at.row;
          if (movePedal(at.row, at.index, to, S.rows[to].length)) { openModShop(id); toast('Moved to Row ' + (to + 1)); }
          else toast('Row ' + (to + 1) + ' is full (6 pedals)');
          break;
        }
        case 'remove': removePedal(id); break;
      }
    }
  });

  el.ms.addEventListener('pointerdown', function (e) {
    const ex = e.target.closest('[data-expr]');
    if (ex && modShopSlot >= 0 && e.button === 0) {
      e.preventDefault();
      exprDrag = true;
      ex.classList.add('is-active');
      try { ex.setPointerCapture(e.pointerId); } catch (err) { /* synthetic */ }
      const apply = function (ev) {
        const track = ex.querySelector('.hb-expr-track') || ex;
        const r = track.getBoundingClientRect();
        setExpression(clamp((ev.clientX - r.left) / Math.max(1, r.width), 0, 1));
      };
      apply(e);
      const mv = function (ev) { apply(ev); };
      const up = function () {
        exprDrag = false;
        ex.classList.remove('is-active');
        ex.removeEventListener('pointermove', mv);
        ex.removeEventListener('pointerup', up);
        ex.removeEventListener('pointercancel', up);
      };
      ex.addEventListener('pointermove', mv);
      ex.addEventListener('pointerup', up);
      ex.addEventListener('pointercancel', up);
      return;
    }
    const kt = e.target.closest('.hb-trim[data-knob-trim]');
    if (kt && modShopSlot >= 0) {
      const id = modShopSlot, ki = +kt.dataset.knobTrim;
      HB.bridge.send('paramBegin', { slot: id, param: 'k' + ki });
      knobTip(kt, id, ki, e.shiftKey);
      bindValueDrag(e, kt, function () { return S.slots[id].k[ki]; }, function (v, fine) {
        setKnob(id, ki, v); updateKnobTrim(kt, id); knobTip(kt, id, ki, fine);
      }, function () { hideTip(); HB.bridge.send('paramEnd', { slot: id, param: 'k' + ki }); });
      return;
    }
    const t = e.target.closest('.hb-trim[data-deep-range]');
    if (!t || modShopSlot < 0) return;
    const id = modShopSlot, key = t.dataset.deepRange, def = HB.deepDef(modelOf(id), key);
    const span = def.max - def.min, accent = modelOf(id).led;
    const tip = function (fine) { showTip(t, def.label, HB.fmtDeep(def, S.slots[id].deep[key]), fine, accent); };
    HB.bridge.send('paramBegin', { slot: id, param: key });
    tip(e.shiftKey);
    bindValueDrag(e, t, function () { return (S.slots[id].deep[key] - def.min) / span; }, function (n, fine) {
      const v = +(def.min + n * span).toFixed(3);
      setDeep(id, key, v);
      updateTrim(t, v);
      tip(fine);
    }, function () { hideTip(); HB.bridge.send('paramEnd', { slot: id, param: key }); });
  });
  el.ms.addEventListener('dblclick', function (e) {
    const kt = e.target.closest('.hb-trim[data-knob-trim]');
    if (kt && modShopSlot >= 0) {
      const id = modShopSlot, ki = +kt.dataset.knobTrim;
      glide('k' + id + '.' + ki, S.slots[id].k[ki], modelOf(id).knobs[ki].def, function (v) {
        if (!S.slots[id]) return;
        setKnob(id, ki, v);
        if (kt.isConnected) updateKnobTrim(kt, id);
      });
      return;
    }
    const t = e.target.closest('.hb-trim[data-deep-range]');
    if (!t || modShopSlot < 0) return;
    const id = modShopSlot, key = t.dataset.deepRange;
    const v0 = S.slots[id].deep[key], def = HB.deepDef(modelOf(id), key).def;
    glide('d' + id + '.' + key, v0, def, function (v) {
      if (!S.slots[id]) return;
      v = +v.toFixed(3);
      setDeep(id, key, v);
      if (t.isConnected) updateTrim(t, v);
    });
  });
  el.ms.addEventListener('keydown', function (e) {
    const d = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1 }[e.key];
    if (!d || modShopSlot < 0 || !e.target.closest) return;
    const kt = e.target.closest('.hb-trim[data-knob-trim]');
    if (kt) {
      e.preventDefault();
      const ki = +kt.dataset.knobTrim;
      setKnob(modShopSlot, ki, S.slots[modShopSlot].k[ki] + d * 0.02);
      updateKnobTrim(kt, modShopSlot);
      return;
    }
    const ex = e.target.closest('[data-expr]');
    if (ex) {
      e.preventDefault();
      const cur = exprUi.rel ? 0 : exprUi.v;
      setExpression(clamp(cur + d * 0.02, 0, 1));
      return;
    }
    const t = e.target.closest('.hb-trim[data-deep-range]');
    if (!t) return;
    e.preventDefault();
    const key = t.dataset.deepRange, def = HB.deepDef(modelOf(modShopSlot), key);
    const v = +clamp(S.slots[modShopSlot].deep[key] + d * (def.max - def.min) / 50, def.min, def.max).toFixed(3);
    setDeep(modShopSlot, key, v);
    updateTrim(t, v);
  });

  /* ------------------------------------------------------------------ */
  /* Pedal Vault                                                          */
  /* ------------------------------------------------------------------ */
  function renderVaultCats() {
    el.vaultCats.innerHTML = HB.CATEGORIES.map(function (c) {
      return '<button type="button" class="hb-chip" role="tab" data-cat="' + c.id + '" aria-selected="' + (c.id === vaultCat) + '">' + esc(c.label) + '</button>';
    }).join('');
  }

  /* Vault search: every word must appear in the block's name, look, homage, category or engines. */
  let vaultQuery = '';
  function vaultHay(p) {
    if (!p.__hay) {
      const cat = (HB.CATEGORIES.filter(function (c) { return c.id === p.cat; })[0] || {}).label || '';
      p.__hay = [p.name, p.sub, p.plate || '', p.homage || '', p.id.replace(/_/g, ' '), cat, p.kind === 'amp' ? 'amp head cab' : 'pedal stompbox']
        .concat(p.engines).join(' ').toLowerCase();
    }
    return p.__hay;
  }
  function vaultList() {
    const q = vaultQuery.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return HB.PEDALS.filter(function (p) {
      if (vaultCat !== 'all' && p.cat !== vaultCat) return false;
      if (!q.length) return true;
      const hay = vaultHay(p);
      return q.every(function (w) { return hay.indexOf(w) >= 0; });
    });
  }
  function renderVault() {
    const full = slotCount() >= HB.MAX_SLOTS;
    const stripH = el.vaultStrip.clientHeight || 200;
    const miniEm = clamp((stripH - 18 - 12 - 34) / 13, 5, 11);
    el.vaultStrip.style.setProperty('--mini-em', miniEm.toFixed(2) + 'px');
    el.vaultStrip.textContent = '';
    const list = vaultList();
    if (!list.length) {
      const msg = document.createElement('div');
      msg.className = 'hb-vault-empty';
      msg.textContent = 'No blocks match \u201c' + vaultQuery.trim() + '\u201d' + (vaultCat !== 'all' ? ' in this category' : '');
      el.vaultStrip.appendChild(msg);
    }
    list.forEach(function (p) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'hb-vault-item';
      b.dataset.model = p.id;
      b.disabled = full;
      b.setAttribute('aria-label', 'Add ' + p.name);
      b.title = p.name + (p.homage ? ' — ' + p.homage : '') + (p.fromDsp ? '' : ' (UI preview: waiting for this block in the DSP build)');
      const mini = document.createElement('span');
      mini.className = 'hb-mini';
      mini.appendChild(HB.renderPedal({ id: -1, model: p.id, k: p.knobs.map(function (k) { return k.def; }), bypass: false }, { static: true }));
      b.appendChild(mini);
      const cat = HB.CATEGORIES.filter(function (c) { return c.id === p.cat; })[0].label;
      b.insertAdjacentHTML('beforeend', '<span class="hb-vi-name">' + esc(p.name) + '</span><span class="hb-vi-cat">' + esc(cat) + ' · ' +
        p.engines.length + (p.kind === 'amp' ? ' voices' : ' engines') + '</span>');
      el.vaultStrip.appendChild(b);
    });
    $$('#hbVaultRow .hb-seg-btn').forEach(function (b) { b.setAttribute('aria-checked', String(+b.dataset.row === vaultRow)); });
  }

  function openVault(row) {
    closeModShop();
    closePresetBrowser();
    if (row != null) vaultRow = row;
    else vaultRow = S.rows[0].length < HB.MAX_PER_ROW ? 0 : 1;
    el.vault.classList.add('is-open');
    el.vault.setAttribute('aria-hidden', 'false');
    el.vaultBtn.setAttribute('aria-expanded', 'true');
    renderVaultCats();
    renderVault();
  }
  function closeVault() {
    if (document.activeElement === el.vaultSearch) el.vaultSearch.blur();
    if (vaultQuery) { vaultQuery = ''; el.vaultSearch.value = ''; }
    el.vault.classList.remove('is-open');
    el.vault.setAttribute('aria-hidden', 'true');
    el.vaultBtn.setAttribute('aria-expanded', 'false');
  }

  el.vaultBtn.addEventListener('click', function () {
    if (el.vault.classList.contains('is-open')) { closeVault(); return; }
    openVault();
    try { el.vaultSearch.focus({ preventScroll: true }); } catch (e) { /* older WebKit */ }
  });
  el.vaultSearch.addEventListener('input', function () { vaultQuery = el.vaultSearch.value; renderVault(); el.vaultStrip.scrollLeft = 0; });
  el.vaultSearch.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    const first = el.vaultStrip.querySelector('.hb-vault-item:not(:disabled)');
    if (first) first.click();
  });
  $('#hbVaultClose').addEventListener('click', closeVault);
  el.vaultCats.addEventListener('click', function (e) {
    const b = e.target.closest('[data-cat]');
    if (!b) return;
    vaultCat = b.dataset.cat;
    renderVaultCats();
    renderVault();
  });
  $('#hbVaultRow').addEventListener('click', function (e) {
    const b = e.target.closest('[data-row]');
    if (!b) return;
    vaultRow = +b.dataset.row;
    renderVault();
  });
  el.vaultStrip.addEventListener('click', function (e) {
    const b = e.target.closest('.hb-vault-item');
    if (!b || b.disabled) return;
    addPedal(b.dataset.model, vaultRow);
    if (S.rows[vaultRow].length >= HB.MAX_PER_ROW && S.rows[1 - vaultRow].length < HB.MAX_PER_ROW) vaultRow = 1 - vaultRow;
    renderVault();
  });
  el.vaultStrip.addEventListener('wheel', function (e) {
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) { el.vaultStrip.scrollLeft += e.deltaY; e.preventDefault(); }
  }, { passive: false });

  /* ------------------------------------------------------------------ */
  /* Rail: presets, latency, flow, bypass all, master knobs, meters       */
  /* ------------------------------------------------------------------ */
  function levelDb(v) { return LEVEL_MIN_DB + v * (LEVEL_MAX_DB - LEVEL_MIN_DB); }

  function arcPath(v) {
    const a0 = -135, a1 = -135 + 270 * clamp(v, 0, 1);
    const p = function (a) { const r = (a - 90) * Math.PI / 180; return [20 + 16 * Math.cos(r), 20 + 16 * Math.sin(r)]; };
    const s = p(a0), e = p(a1);
    if (v <= 0.001) return '';
    return 'M' + s[0].toFixed(2) + ' ' + s[1].toFixed(2) + 'A16 16 0 ' + (a1 - a0 > 180 ? 1 : 0) + ' 1 ' + e[0].toFixed(2) + ' ' + e[1].toFixed(2);
  }
  function syncRknob(node, v, text) {
    node.querySelector('.r-arc').setAttribute('d', arcPath(v));
    node.querySelector('.r-ptr').setAttribute('transform', 'rotate(' + (-135 + 270 * v).toFixed(1) + ' 20 20)');
    node.querySelector('b').textContent = text;
  }

  function syncRail() {
    $('#hbCount').textContent = slotCount() + '/' + HB.MAX_SLOTS;
    $$('#hbFlow .hb-seg-btn').forEach(function (b) { b.setAttribute('aria-checked', String(b.dataset.flow === S.flow)); });
    const bp = $('#hbBypassAll');
    bp.setAttribute('aria-pressed', String(S.bypassAll));
    syncLatency();
    const mix = $('#hbMix'), lvl = $('#hbLevel');
    syncRknob(mix, S.mix, Math.round(S.mix * 100) + '%');
    mix.setAttribute('aria-valuenow', String(Math.round(S.mix * 100)));
    const db = levelDb(S.level);
    syncRknob(lvl, S.level, (db > 0.04 ? '+' : '') + db.toFixed(1) + ' dB');
    lvl.setAttribute('aria-valuenow', db.toFixed(1));
    const leds = $('#hbPowerLeds');
    if (leds.children.length !== HB.MAX_SLOTS) leds.innerHTML = new Array(HB.MAX_SLOTS + 1).join('<i></i>');
    const ids = order();
    Array.prototype.forEach.call(leds.children, function (d, i) { d.classList.toggle('on', i < ids.length); });
    syncPickup();
    fitPresetName(S.presetName || 'Custom Board');
  }

  /* Guitar / pickup input voicing selector (setGlobal {key:'pickup'}). */
  function buildPickupOptions() {
    const groups = [['Guitar', [0, 1, 2, 3, 4, 5, 6, 7]], ['Acoustic & Bass', [8, 9, 10]]];
    let html = '';
    groups.forEach(function (g) {
      const opts = g[1].filter(function (i) { return i < HB.PICKUPS.length; });
      if (!opts.length) return;
      html += '<optgroup label="' + esc(g[0]) + '">' + opts.map(function (i) {
        return '<option value="' + i + '">' + esc(HB.PICKUPS[i]) + '</option>';
      }).join('') + '</optgroup>';
    });
    for (let i = 11; i < HB.PICKUPS.length; i++) html += '<option value="' + i + '">' + esc(HB.PICKUPS[i]) + '</option>';
    el.pickup.innerHTML = html;
  }
  function syncPickup() {
    const v = clamp(S.pickup | 0, 0, HB.PICKUPS.length - 1);
    if (el.pickup.value !== String(v)) el.pickup.value = String(v);
    $('#hbPickup').title = 'Pickup voicing: ' + HB.PICKUPS[v] + (HB.PICKUP_INFO[v] ? ' — ' + HB.PICKUP_INFO[v] : '');
  }
  buildPickupOptions();
  el.pickup.addEventListener('change', function () {
    const v = +el.pickup.value;
    setGlobal('pickup', v);
    toast('Pickup voicing: ' + HB.PICKUPS[v]);
  });

  /* Long preset names never overflow the rail or clip: shorten the text itself
   * (full name stays in the tooltip) until the rail fits its width. */
  function fitPresetName(full) {
    const nameEl = $('#hbPresetName'), rail = $('#hbRail'), btn = $('#hbPresetBtn');
    nameEl.textContent = full;
    btn.title = full;
    let n = full.length;
    while (rail.scrollWidth > rail.clientWidth + 1 && n > 6) {
      n--;
      nameEl.textContent = full.slice(0, n).replace(/[\s\-+&/]+$/, '') + '\u2026';
    }
  }

  function syncLatency() {
    const pill = $('#hbLatency');
    const hq = S.quality !== 'live';
    pill.classList.toggle('is-hq', hq);
    let txt;
    if (!hq) {
      const ms = T && typeof T.latencyMs === 'number' ? T.latencyMs : 0;
      txt = ms.toFixed(1) + ' ms LIVE';
    } else {
      txt = S.quality === 'hq4' ? 'HQ 4x' : 'HQ 2x';
      if (T && typeof T.latencyMs === 'number' && !T.__mock) txt += ' · ' + T.latencyMs.toFixed(1) + ' ms';
    }
    const t = $('#hbLatencyText');
    if (t.textContent !== txt) t.textContent = txt;
    pill.title = hq ? 'Studio HQ: oversampled drives for the cleanest top end. Click to cycle.' :
      'Live mode: zero added latency. Click for Studio HQ oversampling.' +
      (T && typeof T.cpu === 'number' ? (T.__mock ? '  (standalone preview — no DSP attached)' : '  CPU ' + T.cpu.toFixed(1) + '%') : '');
  }

  $('#hbLatency').addEventListener('click', function () {
    const next = { live: 'hq2', hq2: 'hq4', hq4: 'live' }[S.quality] || 'live';
    setGlobal('quality', next);
    toast(next === 'live' ? 'Live mode — 0 samples added latency' : 'Studio HQ ' + (next === 'hq4' ? '4x' : '2x') + ' oversampling');
  });
  $('#hbFlow').addEventListener('click', function (e) {
    const b = e.target.closest('[data-flow]');
    if (!b || b.dataset.flow === S.flow) return;
    setGlobal('flow', b.dataset.flow);
    animateCables(200);
  });
  $('#hbBypassAll').addEventListener('click', function () {
    setGlobal('bypassAll', !S.bypassAll);
    el.deck.classList.toggle('is-bypass-all', S.bypassAll);
  });

  function rknobText(key) { return key === 'mix' ? Math.round(S.mix * 100) + '%' : (levelDb(S.level) > 0.04 ? '+' : '') + levelDb(S.level).toFixed(1) + ' dB'; }
  function bindRknob(node, key, def) {
    const label = key === 'mix' ? 'Master Mix' : 'Master Level';
    node.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      cancelAnimationFrame(glides['g' + key] || 0);
      showTip(node, label, rknobText(key), e.shiftKey);
      bindValueDrag(e, node, function () { return S[key]; }, function (v, fine) {
        setGlobal(key, v);
        showTip(node, label, rknobText(key), fine);
      }, function () { hideTip(); });
    });
    node.addEventListener('dblclick', function () {
      glide('g' + key, S[key], def, function (v) { setGlobal(key, v); showTip(node, label, rknobText(key)); }, function () { hideTip(650); });
    });
    node.addEventListener('wheel', function (e) { e.preventDefault(); setGlobal(key, clamp(S[key] + (e.deltaY > 0 ? -0.01 : 0.01), 0, 1)); }, { passive: false });
    node.addEventListener('keydown', function (e) {
      const d = { ArrowUp: 0.02, ArrowRight: 0.02, ArrowDown: -0.02, ArrowLeft: -0.02 }[e.key];
      if (!d) return;
      e.preventDefault();
      setGlobal(key, clamp(S[key] + d, 0, 1));
    });
  }
  bindRknob($('#hbMix'), 'mix', 1);
  bindRknob($('#hbLevel'), 'level', (0 - LEVEL_MIN_DB) / (LEVEL_MAX_DB - LEVEL_MIN_DB));

  /* ---- Categorized, searchable Preset Browser ---- */
  let pbTab = 'all', pbQuery = '';
  const PICK_SVG = '<svg width="9" height="9" viewBox="0 0 14 14" aria-hidden="true"><rect x="2" y="4.2" width="10" height="5.6" rx="2.2" fill="none" stroke="currentColor" stroke-width="1.5"/><circle cx="4.6" cy="7" r="1" fill="currentColor"/><circle cx="7" cy="7" r="1" fill="currentColor"/><circle cx="9.4" cy="7" r="1" fill="currentColor"/></svg>';

  function presetGear(p) {
    const g = { amps: 0, peds: 0, dots: [], models: [] };
    (p.slots || []).forEach(function (sl) {
      const m = sl && HB.PEDAL_BY_ID[sl.model];
      if (!m) return;
      if (m.kind === 'amp') g.amps++; else g.peds++;
      g.dots.push({ c: m.led, amp: m.kind === 'amp' });
      g.models.push(m.name);
    });
    g.known = !!p.slots;
    return g;
  }
  function gearText(g) {
    if (!g.known) return 'Host preset';
    const parts = [];
    if (g.amps) parts.push(g.amps + (g.amps === 1 ? ' amp' : ' amps'));
    parts.push(g.peds + (g.peds === 1 ? ' pedal' : ' pedals'));
    return parts.join(' · ');
  }
  function presetMatches(p, i, q) {
    if (!q) return true;
    const g = presetGear(p);
    const hay = [p.name, p.category, HB.PICKUPS[HB.presetPickup(p)], p.flow === 'parallel' ? 'parallel' : '', g.models.join(' ')].join(' ').toLowerCase();
    return q.split(/\s+/).every(function (w) { return hay.indexOf(w) >= 0; });
  }
  function inTab(p, tab) {
    if (tab === 'all') return true;
    const t = HB.presetTab(p);
    return !!t && t.id === tab;
  }

  const TRASH_SVG = '<svg width="10" height="10" viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 3.2h7M4.6 3.2V2h2.8v1.2M3.5 3.2l.5 7h4l.5-7" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  function presetItemHTML(x) {
    const p = x.p, g = presetGear(p), t = HB.presetTab(p), pk = HB.presetPickup(p), user = x.u != null;
    const dots = g.dots.map(function (d) { return '<i' + (d.amp ? ' class="amp"' : '') + ' style="--d:' + d.c + '"></i>'; }).join('');
    const sel = user ? (S.preset < 0 && S.presetName === p.name) : x.i === S.preset;
    const item = '<button type="button" class="hb-pb-item' + (user ? ' is-user' : '') + '" role="option" ' + (user ? 'data-u="' + x.u + '"' : 'data-i="' + x.i + '"') +
      ' aria-selected="' + sel + '" style="--c:' + (t ? t.color : '#8f98a7') + '" title="' + esc(p.name + ' · ' + (p.category || 'Uncategorized')) + '">' +
      '<span class="hb-pb-r1"><span class="hb-pb-name">' + esc(p.name) + '</span>' + (p.flow === 'parallel' ? '<span class="hb-pb-flow">PAR</span>' : '') + '</span>' +
      '<span class="hb-pb-r2"><span class="hb-pb-pick" title="Pickup voicing">' + PICK_SVG + esc(HB.PICKUPS[pk]) + '</span>' +
      '<span class="hb-pb-gear">' + esc(gearText(g)) + '</span><span class="hb-pb-dots" aria-hidden="true">' + dots + '</span></span></button>';
    const fk = favKey(x), fav = isFav(fk);
    const star = '<button type="button" class="hb-pb-star" data-fav="' + esc(fk) + '" aria-pressed="' + fav + '" aria-label="' + (fav ? 'Remove ' : 'Add ') + esc(p.name) +
      (fav ? ' from' : ' to') + ' Favorites" title="' + (fav ? 'Remove from Favorites' : 'Add to Favorites') + '">' + STAR_SVG + '</button>';
    if (!user) return '<div class="hb-pb-uwrap">' + item + star + '</div>';
    return '<div class="hb-pb-uwrap is-user">' + item + star + '<button type="button" class="hb-pb-del" data-del="' + x.u + '" aria-label="Delete User preset ' + esc(p.name) +
      '" title="Delete (click twice)">' + TRASH_SVG + '</button></div>';
  }

  /* ---- Preset Favorites (per viewer, localStorage): 'f:<factory name>' / 'u:<User preset name>' ---- */
  const FAV_KEY = 'hypnoboard.favorites.v1';
  const STAR_SVG = '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 .9l1.55 3.2 3.5.48-2.55 2.44.62 3.48L6 8.85 2.88 10.5l.62-3.48L.95 4.58l3.5-.48z"/></svg>';
  let favs = [];
  try { const raw = JSON.parse(window.localStorage.getItem(FAV_KEY) || '[]'); if (Array.isArray(raw)) favs = raw.filter(function (k) { return typeof k === 'string'; }); } catch (e) { favs = []; }
  let pbFavOnly = false;
  function favKey(x) { return (x.u != null ? 'u:' : 'f:') + x.p.name; }
  function isFav(k) { return favs.indexOf(k) >= 0; }
  function toggleFav(k, on) {
    const i = favs.indexOf(k);
    if (on == null) on = i < 0;
    if (on && i < 0) favs.push(k);
    if (!on && i >= 0) favs.splice(i, 1);
    try { window.localStorage.setItem(FAV_KEY, JSON.stringify(favs)); } catch (e) { /* private mode: keep in memory */ }
    return on;
  }

  function renderPresetBrowser() {
    const q = pbQuery.trim().toLowerCase();
    let searched = boardPresets.map(function (p, i) { return { p: p, i: i }; })
      .concat(userPresets.map(function (p, j) { return { p: p, u: j }; }))
      .filter(function (x) { return presetMatches(x.p, x.i, q); });
    const favN = searched.filter(function (x) { return isFav(favKey(x)); }).length;
    if (pbFavOnly) searched = searched.filter(function (x) { return isFav(favKey(x)); });
    $('#hbPbFav').setAttribute('aria-pressed', String(pbFavOnly));
    $('#hbPbFavN').textContent = String(favN);
    el.pbTabs.innerHTML = HB.PRESET_TABS.map(function (t) {
      const n = searched.filter(function (x) { return inTab(x.p, t.id); }).length;
      return '<button type="button" class="hb-pb-tab" role="tab" data-tab="' + t.id + '" aria-selected="' + (t.id === pbTab) + '" style="--c:' + t.color + '">' +
        '<i></i>' + esc(t.label) + '<b>' + n + '</b></button>';
    }).join('');
    const list = searched.filter(function (x) { return inTab(x.p, pbTab); });
    $('#hbPbCount').textContent = list.length + ' / ' + (boardPresets.length + userPresets.length);
    if (!list.length) {
      el.pbList.innerHTML = '<div class="hb-pb-empty">' + (pbFavOnly && !favs.length ?
        'No favorites yet. Click the star on any preset to keep it here.' : pbFavOnly ?
        'No favorites' + (q ? ' match \u201c' + esc(pbQuery.trim()) + '\u201d' : ' in this category') :
        pbTab === 'user' && !q && !userPresets.length ?
        'No User presets yet. Name your board below and press Save.' :
        'No presets match' + (q ? ' “' + esc(pbQuery.trim()) + '”' : ' this category')) + '</div>';
      return;
    }
    el.pbList.innerHTML = list.map(presetItemHTML).join('');
  }

  function positionPresetBrowser() {
    const b = $('#hbPresetBtn').getBoundingClientRect();
    const vw = window.innerWidth, vh = window.innerHeight, M = 8;
    const w = Math.min(612, vw - 2 * M);
    const top = Math.round(b.bottom + 6);
    el.pb.style.width = w + 'px';
    el.pb.style.left = Math.round(clamp(b.left - 26, M, vw - w - M)) + 'px';
    el.pb.style.top = top + 'px';
    el.pb.style.maxHeight = Math.max(160, vh - top - M) + 'px';
  }
  function openPresetBrowser() {
    closeModShop();
    closeVault();
    const t = S.preset < 0 ? HB.PRESET_TABS.filter(function (x) { return x.id === 'user'; })[0] : HB.presetTab(boardPresets[S.preset] || {});
    if (pbTab !== 'all' && (!t || t.id !== pbTab)) pbTab = 'all';
    closeJsonDrawer();
    el.pb.hidden = false;
    renderPresetBrowser();
    positionPresetBrowser();
    $('#hbPresetBtn').setAttribute('aria-expanded', 'true');
    const sel = el.pbList.querySelector('[aria-selected="true"]');
    if (sel) sel.scrollIntoView({ block: 'nearest' });
    try { el.pbSearch.focus({ preventScroll: true }); } catch (e) { el.pbSearch.focus(); }
  }
  function closePresetBrowser() {
    if (el.pb.hidden) return;
    el.pb.hidden = true;
    $('#hbPresetBtn').setAttribute('aria-expanded', 'false');
  }
  $('#hbPresetBtn').addEventListener('click', function () { el.pb.hidden ? openPresetBrowser() : closePresetBrowser(); });
  $('#hbPbClose').addEventListener('click', closePresetBrowser);
  $('#hbPbFav').addEventListener('click', function () { pbFavOnly = !pbFavOnly; renderPresetBrowser(); el.pbList.scrollTop = 0; });
  el.pbSearch.addEventListener('input', function () { pbQuery = el.pbSearch.value; renderPresetBrowser(); });
  el.pbTabs.addEventListener('click', function (e) {
    const b = e.target.closest('[data-tab]');
    if (!b) return;
    pbTab = b.dataset.tab;
    renderPresetBrowser();
    el.pbList.scrollTop = 0;
  });
  el.pbList.addEventListener('click', function (e) {
    const star = e.target.closest('[data-fav]');
    if (star) {
      const on = toggleFav(star.dataset.fav);
      const name = star.dataset.fav.slice(2);
      renderPresetBrowser();
      const again = el.pbList.querySelector('[data-fav="' + (window.CSS && CSS.escape ? CSS.escape(star.dataset.fav) : star.dataset.fav) + '"]');
      if (again) try { again.focus({ preventScroll: true }); } catch (err) { again.focus(); }
      toast(on ? '\u2605 Added ' + name + ' to Favorites' : 'Removed ' + name + ' from Favorites');
      return;
    }
    const del = e.target.closest('[data-del]');
    if (del) { deleteUserPreset(+del.dataset.del, del); return; }
    const ub = e.target.closest('[data-u]');
    if (ub) {
      const u = userPresets[+ub.dataset.u];
      if (!u) return;
      loadUserBoard(u);
      closePresetBrowser();
      toast('Loaded User preset ' + u.name);
      return;
    }
    const b = e.target.closest('[data-i]');
    if (!b) return;
    loadBoardPreset(+b.dataset.i);
    closePresetBrowser();
    toast('Loaded ' + boardPresets[+b.dataset.i].name);
  });
  el.pb.addEventListener('keydown', function (e) {
    if (e.target.closest && e.target.closest('textarea, #hbUserName')) return;
    const items = $$('.hb-pb-item', el.pbList);
    if (e.key === 'Enter' && e.target === el.pbSearch) {
      e.preventDefault();
      if (items[0]) items[0].click();
      return;
    }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const i = items.indexOf(document.activeElement);
    const n = e.key === 'ArrowDown' ? (i < 0 ? 0 : Math.min(items.length - 1, i + 1)) : i - 1;
    if (n < 0) el.pbSearch.focus();
    else if (items[n]) items[n].focus();
  });
  /* ---- Inspire Me: a cohesive random rig (pickup + [dynamics] + drive + amp + mod + time [+ time]) ----
   * Each theme keeps the parts in one musical world; blocks start from one of their own factory
   * presets (or their defaults) with a little jitter, and gain sits in the theme's range. */
  const INSPIRE_THEMES = [
    { label: 'Classic Rock', pickups: [4, 5, 3], gain: [0.45, 0.7], wet: [0.18, 0.32], dyn: ['dyna_squeeze'],
      drive: ['screamer_808', 'centaur_gold', 'blues_driver', 'tube_driver', 'rodent_pro', 'king_tone'], amp: ['lion_68', 'hiwatt_100', 'soldano_100', 'ruby_63', 'orange_rock', 'friedman_be', 'tweed_champ'],
      mod: ['uni_vibe', 'phase_900', 'trem_twin', 'rotary_cab', 'ce200_chorus'], time: ['carbon_tape', 'space_echo', 'dl4000', 'spring_tank'] },
    { label: 'Boutique Clean', pickups: [2, 1, 7], gain: [0.2, 0.42], wet: [0.2, 0.35], dyn: ['dyna_squeeze', 'bus_glue'],
      drive: ['ep_preamp', 'centaur_gold', 'tube_driver', 'blues_driver', 'king_tone'], amp: ['dream_65', 'dumble_ods', 'jazz_120', 'ruby_63', 'hiwatt_100', 'tweed_champ'],
      mod: ['ce200_chorus', 'trem_twin', 'uni_vibe', 'rotary_cab', 'flange_mistress', 'vb20_vib'], time: ['spring_tank', 'azure_sky', 'space_echo', 'dl4000'] },
    { label: 'Ambient Wash', pickups: [1, 2, 7], gain: [0.2, 0.45], wet: [0.35, 0.55], dyn: ['slow_gear', 'bus_glue', 'dyna_squeeze'], time2: ['shimmer_cloud', 'azure_sky', 'micro_gran', 'freeze_pad'],
      drive: ['tube_driver', 'ep_preamp', 'tape_sat', 'woolly_pi'], amp: ['dream_65', 'jazz_120', 'dumble_ods'],
      mod: ['ce200_chorus', 'flange_mistress', 'lofi_vinyl', 'uni_vibe', 'dim_rack'], time: ['space_echo', 'carbon_tape', 'dl4000', 'micro_gran'] },
    { label: 'Modern Metal', pickups: [6], gain: [0.62, 0.88], wet: [0.12, 0.24], dyn: ['noise_gate'], dynFirst: 1,
      drive: ['screamer_808', 'chainsaw_hm', 'rodent_pro'], amp: ['recto_dual', 'soldano_100', 'lion_68', 'orange_rock', 'peavey_5150', 'friedman_be'],
      mod: ['flange_mistress', 'phase_900', 'ring_thing'], time: ['dl4000', 'carbon_tape', 'space_echo'] },
    { label: 'Psych Fuzz', pickups: [1, 5, 3], gain: [0.6, 0.9], wet: [0.22, 0.4], dyn: ['dyna_squeeze'],
      drive: ['fuzz_face', 'octave_fuzz', 'woolly_pi', 'harm_perc'], amp: ['orange_rock', 'hiwatt_100', 'lion_68', 'ruby_63', 'tweed_champ'],
      mod: ['uni_vibe', 'ring_thing', 'phase_900', 'rotary_cab'], time: ['space_echo', 'carbon_tape', 'spring_tank'] },
    { label: 'Synth Lab', pickups: [0, 6], gain: [0.35, 0.65], wet: [0.25, 0.42], dyn: ['bus_glue'],
      drive: ['octave_fuzz', 'arcade_crush', 'tape_sat'], amp: ['jazz_120', 'nam_rig', 'dumble_ods'],
      mod: ['synth_9', 'ring_thing', 'flange_mistress', 'lofi_vinyl', 'seek_wah'], time: ['micro_gran', 'dl4000', 'space_echo', 'hypno_portal', 'freeze_pad'] },
    { label: 'Bass Rig', pickups: [9, 10], gain: [0.3, 0.6], wet: [0.12, 0.25], dyn: ['bus_glue', 'dyna_squeeze'], dynFirst: 1,
      drive: ['woolly_pi', 'rodent_pro', 'tape_sat'], amp: ['svt_bass', 'bass_di'],
      mod: ['ce200_chorus', 'synth_9', 'cry_wah'], time: ['carbon_tape', 'space_echo'] },
  ];
  const INSPIRE_WORDS = [['Velvet', 'Neon', 'Midnight', 'Golden', 'Cosmic', 'Rusty', 'Crystal', 'Smoky', 'Electric', 'Lunar', 'Amber', 'Violet'],
    ['Haze', 'Highway', 'Cathedral', 'Swirl', 'Engine', 'Tide', 'Glow', 'Bloom', 'Storm', 'Mirage', 'Comet', 'Lantern']];
  function inspireRng(seed) {
    if (seed == null) return Math.random;
    let a = (seed | 0) || 1;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  function inspireRig(seed) {
    const rnd = inspireRng(seed);
    const pick = function (a) { return a[Math.floor(rnd() * a.length) % a.length]; };
    const pool = function (ids, cat) {
      /* With a plugin attached, only offer blocks its DSP build actually has. */
      const ok = function (m) { return !!m && (m.fromDsp || !HB.bridge.native); };
      const have = (ids || []).filter(function (id) { return ok(HB.PEDAL_BY_ID[id]); });
      return have.length ? have : HB.PEDALS.filter(function (m) { return m.cat === cat && m.kind !== 'amp' && ok(m); }).map(function (m) { return m.id; });
    };
    const th = pick(INSPIRE_THEMES);
    const lerp = function (r) { return r[0] + rnd() * (r[1] - r[0]); };
    const jit = function (v, d) { return clamp(v + (rnd() * 2 - 1) * d, 0, 1); };
    function block(id, role) {
      const m = HB.PEDAL_BY_ID[id];
      const pr = m.presets && m.presets.length && rnd() < 0.75 ? pick(m.presets) : null;
      const k = m.knobs.map(function (kn, i) { return jit(pr && pr.k[i] != null ? pr.k[i] : kn.def, pr ? 0.05 : 0.1); });
      m.knobs.forEach(function (kn, i) {
        const L = kn.label.toLowerCase();
        if ((role === 'amp' && i === 0) || (role === 'drive' && /gain|drive|dist|fuzz|boost|sat|preamp|sustain/.test(L))) k[i] = lerp(th.gain);
        else if (role === 'drive' && /level|volume|output|out/.test(L)) k[i] = clamp(k[i], 0.42, 0.65);
        else if (role === 'amp' && /master|output|volume/.test(L)) k[i] = clamp(k[i], 0.4, 0.65);
        else if (/^(mix|mixer|blend|echo|echo vol|reverb|reverb vol)$/.test(L) && (role === 'time' || role === 'time2')) k[i] = lerp(th.wet);
        else if (/feedback|repeat|decay|intens|regen/.test(L)) k[i] = Math.min(k[i], th.wet[1] > 0.4 ? 0.75 : 0.6);
      });
      const engine = pr ? pr.engine | 0 : (rnd() < 0.5 ? 0 : Math.floor(rnd() * m.engines.length));
      return { model: id, bypass: false, engine: clamp(engine, 0, m.engines.length - 1), k: k };
    }
    const chain = [];
    const dyn = rnd() < (th.dynFirst ? 0.8 : 0.45) ? pick(pool(th.dyn, 'dyn')) : null;
    if (dyn) chain.push(block(dyn, 'dyn'));
    chain.push(block(pick(pool(th.drive, 'drive')), 'drive'));
    chain.push(block(pick(pool(th.amp, 'amp')), 'amp'));
    chain.push(block(pick(pool(th.mod, 'mod')), 'mod'));
    const t1 = pick(pool(th.time, 'time'));
    chain.push(block(t1, 'time'));
    if (th.time2 && rnd() < 0.7) {
      const t2 = pool(th.time2, 'time').filter(function (id) { return id !== t1; });
      if (t2.length) chain.push(block(pick(t2), 'time2'));
    }
    const slots = [];
    for (let i = 0; i < HB.MAX_SLOTS; i++) slots.push(i < chain.length ? chain[i] : null);
    const name = pick(INSPIRE_WORDS[0]) + ' ' + pick(INSPIRE_WORDS[1]) + ' \u00b7 ' + th.label;
    return { name: name, theme: th.label, flow: 'serial', pickup: pick(th.pickups), slots: slots };
  }
  function inspire(seed) {
    const rig = normBoard(inspireRig(seed));
    if (!rig) return null;
    loadUserBoard(rig);
    const inp = $('#hbUserName');
    if (inp) inp.value = rig.name;
    toast('Inspired: ' + rig.name + ' \u00b7 press Save to keep it');
    return { name: rig.name, pickup: rig.pickup, models: rig.slots.filter(Boolean).map(function (x) { return x.model; }) };
  }
  $('#hbInspire').addEventListener('click', function () { inspire(); });

  /* ---- Keyboard shortcuts: Cmd/Ctrl+K or / = Preset Browser search, [ / ] = previous / next preset ---- */
  function stepPreset(d) {
    const n = boardPresets.length;
    if (!n) return;
    const i = S.preset < 0 ? (d > 0 ? 0 : n - 1) : (S.preset + d + n) % n;
    loadBoardPreset(i);
    return i;
  }
  function focusPresetSearch() {
    if (el.pb.hidden) openPresetBrowser();
    try { el.pbSearch.focus({ preventScroll: true }); } catch (e) { el.pbSearch.focus(); }
    el.pbSearch.select();
  }
  function isTyping(t) {
    return !!t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
  }
  document.addEventListener('keydown', function (e) {
    if (e.defaultPrevented || drag) return;
    if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && (e.key === 'k' || e.key === 'K')) {
      e.preventDefault();
      focusPresetSearch();
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey || isTyping(e.target)) return;
    if (e.key === '/') { e.preventDefault(); focusPresetSearch(); }
    else if (e.key === '[' || e.key === ']') {
      e.preventDefault();
      const i = stepPreset(e.key === ']' ? 1 : -1);
      if (i != null && boardPresets[i]) toast(boardPresets[i].name);
    }
  });

  /* ---- User presets (localStorage) + board JSON export / import ---- */
  const UP_KEY = 'hypnoboard.userPresets.v1', DECK_KEY = 'hypnoboard.deck';
  const OS_KEYS = ['auto', 'live', 'hq2', 'hq4'];
  function lsGet(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { window.localStorage.setItem(k, v); return true; } catch (e) { return false; } }

  /* The current board as portable JSON: slot index 0..5 = Row 1, 6..11 = Row 2 (same
   * layout as hb_presets.h), so knobs, engines, bypass and every Mod-Shop setting travel
   * — including amp cab / mic blend / room / tube sag — plus pickup, flow, mix and level. */
  function boardJSON(name) {
    const slots = [];
    for (let i = 0; i < HB.MAX_SLOTS; i++) slots.push(null);
    for (let r = 0; r < 2; r++) S.rows[r].forEach(function (id, i) {
      const s = S.slots[id];
      const deep = Object.assign({}, s.deep);
      if ('os' in deep) deep.os = OS_KEYS[deep.os | 0] || 'auto';
      slots[r * HB.MAX_PER_ROW + i] = { model: s.model, bypass: !!s.bypass, engine: s.engine | 0,
        k: s.k.map(function (v) { return +(+v).toFixed(4); }), deep: deep };
    });
    return { format: 'hypnoboard.board', version: 1, name: name, category: 'User', flow: S.flow, pickup: S.pickup | 0,
      pickupName: HB.PICKUPS[S.pickup | 0], mix: +S.mix.toFixed(4), levelDb: +levelDb(S.level).toFixed(2), slots: slots };
  }

  /* Validate any board JSON (ours, a factory-preset shape or host board state) into a User preset. */
  function normBoard(b) {
    if (!b || typeof b !== 'object' || Array.isArray(b)) return null;
    if (b.board && typeof b.board === 'object' && !b.slots) b = Object.assign({ name: b.name }, b.board);
    let arr = null;
    if (Array.isArray(b.slots)) arr = b.slots.slice(0, HB.MAX_SLOTS);
    else if (b.slots && typeof b.slots === 'object' && Array.isArray(b.rows)) {
      arr = [];
      b.rows.slice(0, 2).forEach(function (row, r) {
        (Array.isArray(row) ? row : []).slice(0, HB.MAX_PER_ROW).forEach(function (id, i) { arr[r * HB.MAX_PER_ROW + i] = b.slots[id]; });
      });
    }
    if (!arr) return null;
    const slots = [];
    let n = 0;
    for (let i = 0; i < HB.MAX_SLOTS; i++) {
      const s = arr[i], m = s && typeof s === 'object' && HB.PEDAL_BY_ID[s.model];
      if (!m) { slots.push(null); continue; }
      const deep = {};
      if (s.deep && typeof s.deep === 'object') Object.keys(s.deep).forEach(function (key) {
        let v = s.deep[key];
        if (key === 'os' && typeof v === 'string') v = Math.max(0, OS_KEYS.indexOf(v));
        if (typeof v === 'boolean') v = v ? 1 : 0;
        if (typeof v === 'number' && isFinite(v) && m.deep.indexOf(key) >= 0) deep[key] = v;
      });
      slots.push({ model: m.id, bypass: !!s.bypass, engine: clamp(s.engine | 0, 0, m.engines.length - 1), deep: deep,
        k: m.knobs.map(function (kn, ki) { const v = Array.isArray(s.k) ? +s.k[ki] : NaN; return isFinite(v) ? clamp(v, 0, 1) : kn.def; }) });
      n++;
    }
    if (!n) return null;
    let level = typeof b.level === 'number' ? b.level : null;
    if (level == null && typeof b.levelDb === 'number') level = (b.levelDb - LEVEL_MIN_DB) / (LEVEL_MAX_DB - LEVEL_MIN_DB);
    return {
      name: String(b.name || 'Imported Board').replace(/\s+/g, ' ').trim().slice(0, 40) || 'Imported Board',
      category: 'User', flow: b.flow === 'parallel' ? 'parallel' : 'serial',
      pickup: clamp((typeof b.pickup === 'number' ? b.pickup : 0) | 0, 0, HB.PICKUPS.length - 1),
      mix: clamp(typeof b.mix === 'number' ? b.mix : 1, 0, 1),
      level: clamp(level == null ? (0 - LEVEL_MIN_DB) / (LEVEL_MAX_DB - LEVEL_MIN_DB) : level, 0, 1),
      slots: slots,
    };
  }

  let userPresets = [];
  try {
    const raw = JSON.parse(lsGet(UP_KEY) || '[]');
    if (Array.isArray(raw)) userPresets = raw.map(normBoard).filter(Boolean);
  } catch (e) { userPresets = []; }
  function storeUserPresets() { return lsSet(UP_KEY, JSON.stringify(userPresets)); }
  function putUserPreset(u) {
    const i = userPresets.findIndex(function (x) { return x.name.toLowerCase() === u.name.toLowerCase(); });
    if (i >= 0) userPresets[i] = u; else userPresets.push(u);
    return { replaced: i >= 0, stored: storeUserPresets() };
  }

  function loadUserBoard(u) {
    const st = { preset: -1, presetName: u.name, flow: u.flow, quality: S.quality, bypassAll: false, pickup: u.pickup,
      mix: u.mix, level: u.level, rows: [[], []], slots: {} };
    u.slots.forEach(function (ps, si) {
      if (!ps || !HB.PEDAL_BY_ID[ps.model]) return;
      st.slots[si] = makeSlot(si, ps.model, ps);
      st.rows[si < HB.MAX_PER_ROW ? 0 : 1].push(si);
    });
    closeModShop();
    applyBoard(st);
    if (!el.pb.hidden) renderPresetBrowser();
  }

  function saveUserPreset(name) {
    const inp = $('#hbUserName');
    name = String(name != null ? name : inp.value).replace(/\s+/g, ' ').trim().slice(0, 40);
    if (!name) name = S.preset < 0 && S.presetName ? S.presetName : 'My Board ' + (userPresets.length + 1);
    if (!slotCount()) { toast('Add a pedal first, there is nothing to save'); return null; }
    const u = normBoard(boardJSON(name));
    const r = putUserPreset(u);
    S.preset = -1;
    S.presetName = u.name;
    fitPresetName(u.name);
    inp.value = '';
    pbTab = 'user';
    if (!el.pb.hidden) renderPresetBrowser();
    toast((r.replaced ? 'Updated' : 'Saved') + ' User preset ' + u.name + (r.stored ? '' : ' (this session only)'));
    return u;
  }

  let delArm = -1, delT = 0;
  function deleteUserPreset(j, btn) {
    const u = userPresets[j];
    if (!u) return;
    if (delArm !== j) {
      delArm = j;
      clearTimeout(delT);
      delT = setTimeout(function () { delArm = -1; if (btn && btn.isConnected) btn.classList.remove('is-armed'); }, 2500);
      $$('.hb-pb-del.is-armed', el.pbList).forEach(function (x) { x.classList.remove('is-armed'); });
      if (btn) btn.classList.add('is-armed');
      toast('Click the bin again to delete ' + u.name);
      return;
    }
    delArm = -1;
    userPresets.splice(j, 1);
    storeUserPresets();
    renderPresetBrowser();
    toast('Deleted User preset ' + u.name);
  }

  const jd = { box: $('#hbPbJson'), text: $('#hbPbJsonText'), btn: $('#hbPbImport') };
  function openJsonDrawer(txt) {
    jd.box.hidden = false;
    jd.btn.setAttribute('aria-expanded', 'true');
    jd.text.value = txt || '';
    $('#hbPbFile').hidden = !!HB.bridge.native; // the plugin window has no browser file picker
  }
  function closeJsonDrawer() {
    jd.box.hidden = true;
    jd.btn.setAttribute('aria-expanded', 'false');
  }
  function copyText(t) {
    const fallback = function () {
      jd.text.focus();
      jd.text.select();
      let ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      return ok;
    };
    if (navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext) {
      return Promise.race([navigator.clipboard.writeText(t).then(function () { return true; }),
        new Promise(function (_, rej) { setTimeout(rej, 800); })]).catch(fallback);
    }
    return Promise.resolve(fallback());
  }
  function exportBoard() {
    const json = JSON.stringify(boardJSON(S.presetName || 'Custom Board'), null, 1);
    openJsonDrawer(json);
    copyText(json).then(function (ok) { toast(ok ? 'Board JSON copied to the clipboard' : 'Board JSON is below, select it and copy'); });
    return json;
  }
  function importBoard(txt) {
    let data;
    try { data = JSON.parse(String(txt || '').trim()); } catch (e) { toast('That is not valid board JSON'); return null; }
    const list = Array.isArray(data) ? data : (data && Array.isArray(data.presets) ? data.presets : [data]);
    const got = list.map(normBoard).filter(Boolean);
    if (!got.length) { toast('No HypnoBoard pedals found in that JSON'); return null; }
    got.forEach(putUserPreset);
    loadUserBoard(got[0]);
    pbTab = 'user';
    closeJsonDrawer();
    if (!el.pb.hidden) renderPresetBrowser();
    toast(got.length > 1 ? 'Added ' + got.length + ' boards to User presets' : 'Added \u201c' + got[0].name + '\u201d to User presets');
    return got[0];
  }
  $('#hbUserSave').addEventListener('click', function () { saveUserPreset(); });
  $('#hbUserName').addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); saveUserPreset(); } });
  $('#hbPbExport').addEventListener('click', exportBoard);
  jd.btn.addEventListener('click', function () {
    if (!jd.box.hidden && !jd.text.value) { closeJsonDrawer(); return; }
    openJsonDrawer('');
    try { jd.text.focus({ preventScroll: true }); } catch (e) { jd.text.focus(); }
  });
  $('#hbPbCopy').addEventListener('click', function () {
    if (!jd.text.value.trim()) { exportBoard(); return; }
    copyText(jd.text.value).then(function (ok) { toast(ok ? 'Copied' : 'Select the JSON and copy it'); });
  });
  $('#hbPbLoadJson').addEventListener('click', function () { importBoard(jd.text.value); });
  $('#hbPbFile').addEventListener('click', function () {
    fileInput.value = '';
    fileInput.accept = '.json,application/json';
    fileInput.onchange = function () {
      const f = fileInput.files && fileInput.files[0];
      if (!f) return;
      const rd = new FileReader();
      rd.onload = function () { jd.text.value = String(rd.result || ''); importBoard(jd.text.value); };
      rd.readAsText(f);
    };
    fileInput.click();
  });

  /* ---- Pedalboard deck finish (per viewer, localStorage) ---- */
  function setDeck(id, quiet) {
    const d = HB.DECKS.filter(function (x) { return x.id === id; })[0] || HB.DECKS[0];
    el.app.dataset.deck = d.id;
    lsSet(DECK_KEY, d.id);
    $$('#hbDeckSw [data-deck]').forEach(function (b) { b.setAttribute('aria-checked', String(b.dataset.deck === d.id)); });
    if (typeof syncLooksName === 'function' && cableStyle) syncLooksName();
    if (!quiet) toast('Deck finish: ' + d.label);
    return d.id;
  }
  $('#hbDeckSw').insertAdjacentHTML('beforeend', HB.DECKS.map(function (d) {
    return '<button type="button" class="hb-deckbtn" role="radio" data-deck="' + d.id + '" aria-checked="false" aria-label="' + esc(d.label) +
      ' deck" title="' + esc(d.label + ' · ' + d.hint) + '" style="--sw:' + d.sw + '"></button>';
  }).join(''));
  $('#hbDeckSw').addEventListener('click', function (e) { const b = e.target.closest('[data-deck]'); if (b) setDeck(b.dataset.deck); });
  setDeck(lsGet(DECK_KEY) || 'pedaltrain', true);

  /* ---- Patch cable style (per viewer, localStorage) ---- */
  const CABLE_KEY = 'hypnoboard.cable';
  function syncLooksName() {
    const d = HB.DECKS.filter(function (x) { return x.id === el.app.dataset.deck; })[0] || HB.DECKS[0];
    $('#hbLooksName').textContent = d.label + ' \u00b7 ' + cableStyle.label;
  }
  function setCable(id, quiet) {
    const c = HB.CABLES.filter(function (x) { return x.id === id; })[0] || HB.CABLES[0];
    cableStyle = c;
    el.app.dataset.cable = c.id;
    lsSet(CABLE_KEY, c.id);
    $$('#hbCableSw [data-cable]').forEach(function (b) { b.setAttribute('aria-checked', String(b.dataset.cable === c.id)); });
    syncLooksName();
    drawCables();
    if (!quiet) toast('Patch cables: ' + c.label);
    return c.id;
  }
  $('#hbCableSw').insertAdjacentHTML('beforeend', HB.CABLES.map(function (c) {
    return '<button type="button" class="hb-deckbtn hb-cablebtn" role="radio" data-cable="' + c.id + '" aria-checked="false" aria-label="' + esc(c.label) +
      ' cables" title="' + esc(c.label + ' \u00b7 ' + c.hint) + '" style="--sw:' + c.sw + '"></button>';
  }).join(''));
  $('#hbCableSw').addEventListener('click', function (e) { const b = e.target.closest('[data-cable]'); if (b) setCable(b.dataset.cable); });
  setCable(lsGet(CABLE_KEY) || 'tweed', true);

  $('#hbPresetPrev').addEventListener('click', function () { stepPreset(-1); });
  $('#hbPresetNext').addEventListener('click', function () { stepPreset(1); });

  /* ---- File loaders (NAM Neural Rig .nam model + .wav cab IR) ---- */
  const fileInput = $('#hbFileInput');
  function pickFile(id, kind) {
    const fk = HB.FILE_KINDS[kind] || {};
    HB.bridge.send('pickFile', { slot: id, kind: kind });
    if (HB.bridge.native) {
      /* The host opens its own file dialog and answers __hbFileLoaded. */
      const key = id + ':' + kind;
      filePending[key] = setTimeout(function () { filePending[key] = 0; if (modShopSlot === id) openModShop(id); }, 30000);
      if (modShopSlot === id) openModShop(id);
      return;
    }
    /* Standalone preview: a browser file picker; the name is shown but no DSP loads it. */
    fileInput.value = '';
    fileInput.accept = fk.accept || '';
    fileInput.onchange = function () {
      const f = fileInput.files && fileInput.files[0];
      if (f) applyFile({ slot: id, kind: kind, name: f.name, ok: true, preview: true });
    };
    fileInput.click();
  }
  function applyFile(f) {
    const id = +f.slot, s = S.slots[id];
    if (!s || !f.kind) return;
    const key = id + ':' + f.kind;
    clearTimeout(filePending[key]);
    filePending[key] = 0;
    const fk = HB.FILE_KINDS[f.kind] || { label: f.kind };
    const name = f.name ? String(f.name).replace(/^.*[\\/]/, '') : '';
    if (f.ok === false) {
      if (f.error) toast('Could not load ' + (name || fk.label) + ': ' + f.error);
    } else {
      const files = Object.assign({}, s.files || {});
      files[f.kind] = name || undefined;
      s.files = JSON.parse(JSON.stringify(files));
      toast(name ? fk.label + ' loaded: ' + HB.shortFile(name, 34) + (f.preview ? ' (preview, no DSP attached)' : '') : fk.label + ' unloaded');
    }
    syncExtras(id);
    if (modShopSlot === id) openModShop(id);
  }
  HB.bridge.on('file', applyFile);

  /* ---- A / B rig compare: two full-board snapshots, instant switch ---- */
  const AB = { cur: 'A', A: null, B: null };
  const OS_NAMES = ['auto', 'live', 'hq2', 'hq4'];
  function hostState(st) {
    const slots = {};
    Object.keys(st.slots).forEach(function (k) {
      const sl = st.slots[k], deep = Object.assign({}, sl.deep);
      if ('os' in deep) deep.os = OS_NAMES[deep.os | 0] || 'auto';
      slots[k] = { model: sl.model, bypass: !!sl.bypass, solo: !!sl.solo, hold: !!sl.hold, engine: sl.engine | 0, k: sl.k.slice(), deep: deep };
      if (sl.files) slots[k].files = Object.assign({}, sl.files);
    });
    return { preset: st.preset, flow: st.flow, quality: st.quality, bypassAll: st.bypassAll, mix: st.mix, level: st.level,
      levelDb: +levelDb(st.level).toFixed(2), pickup: st.pickup, rows: st.rows.map(function (r) { return r.slice(); }), slots: slots };
  }
  function applyBoard(st) {
    st = JSON.parse(JSON.stringify(st));
    ['preset', 'presetName', 'flow', 'quality', 'bypassAll', 'pickup', 'mix', 'level'].forEach(function (k) { if (k in st) S[k] = st[k]; });
    S.rows = st.rows;
    S.slots = {};
    Object.keys(st.slots).forEach(function (k) { S.slots[+k] = st.slots[k]; });
    if (modShopSlot >= 0 && !S.slots[modShopSlot]) closeModShop();
    el.deck.classList.toggle('is-bypass-all', S.bypassAll);
    render();
    if (modShopSlot >= 0) openModShop(modShopSlot);
    HB.bridge.send('setBoardState', { state: hostState(st) });
  }
  function syncAB() {
    $$('#hbAB [data-ab]').forEach(function (b) {
      const w = b.dataset.ab;
      b.setAttribute('aria-checked', String(w === AB.cur));
      b.classList.toggle('has-snap', !!AB[w] || w === AB.cur);
    });
  }
  function abSelect(which) {
    if ((which !== 'A' && which !== 'B') || which === AB.cur) return;
    const other = AB.cur, fresh = !AB[which];
    AB[other] = snapshot();
    AB.cur = which;
    if (fresh) AB[which] = snapshot();
    else applyBoard(AB[which]);
    syncAB();
    toast(fresh ? 'Rig ' + which + ' starts as a copy of Rig ' + other + ', tweak away' : 'Comparing Rig ' + which);
  }
  function abStore(which) {
    if (which !== 'A' && which !== 'B') return;
    AB[which] = snapshot();
    if (which !== AB.cur) AB[AB.cur] = snapshot();
    syncAB();
    toast('Current board stored in Rig ' + which);
  }
  $('#hbAB').addEventListener('click', function (e) {
    const b = e.target.closest('[data-ab]');
    if (!b) return;
    if (e.shiftKey) abStore(b.dataset.ab); else abSelect(b.dataset.ab);
  });
  syncAB();

  /* ---- 32-step Board Undo / Redo ---- */
  const UNDO = { stack: [], idx: -1, restoring: false, timer: 0, userEdited: false };
  ['pointerdown', 'keydown', 'wheel'].forEach(function (ev) {
    el.app.addEventListener(ev, function () { UNDO.userEdited = true; }, { capture: true, passive: true });
  });
  const undoBtnEl = $('#hbUndoBtn'), redoBtnEl = $('#hbRedoBtn');
  function syncUndoUI() {
    if (undoBtnEl) undoBtnEl.disabled = UNDO.idx <= 0;
    if (redoBtnEl) redoBtnEl.disabled = UNDO.idx < 0 || UNDO.idx >= UNDO.stack.length - 1;
  }
  function pushBoardUndo(immediate) {
    if (UNDO.restoring) return;
    const commit = function () {
      const snap = snapshot();
      const sJson = JSON.stringify(snap);
      if (UNDO.idx >= 0 && UNDO.stack[UNDO.idx].json === sJson) return;
      UNDO.stack.splice(UNDO.idx + 1);
      UNDO.stack.push({ snap: snap, json: sJson });
      if (UNDO.stack.length > 32) UNDO.stack.shift();
      UNDO.idx = UNDO.stack.length - 1;
      syncUndoUI();
    };
    clearTimeout(UNDO.timer);
    if (immediate) commit();
    else UNDO.timer = setTimeout(commit, 220);
  }
  function flushPendingUndo() {
    if (UNDO.timer) {
      clearTimeout(UNDO.timer);
      UNDO.timer = 0;
      pushBoardUndo(true);
    }
  }
  function boardUndo() {
    flushPendingUndo();
    if (UNDO.idx <= 0) return false;
    UNDO.restoring = true;
    try {
      UNDO.idx--;
      applyBoard(UNDO.stack[UNDO.idx].snap);
      syncUndoUI();
      toast('Undid board change');
    } finally { UNDO.restoring = false; }
    return true;
  }
  function boardRedo() {
    flushPendingUndo();
    if (UNDO.idx < 0 || UNDO.idx >= UNDO.stack.length - 1) return false;
    UNDO.restoring = true;
    try {
      UNDO.idx++;
      applyBoard(UNDO.stack[UNDO.idx].snap);
      syncUndoUI();
      toast('Redid board change');
    } finally { UNDO.restoring = false; }
    return true;
  }
  if (undoBtnEl) undoBtnEl.addEventListener('click', boardUndo);
  if (redoBtnEl) redoBtnEl.addEventListener('click', boardRedo);
  document.addEventListener('pointerup', function () { pushBoardUndo(false); });
  document.addEventListener('change', function () { pushBoardUndo(false); });
  document.addEventListener('wheel', function () { pushBoardUndo(false); }, { passive: true });
  document.addEventListener('dblclick', function () { pushBoardUndo(false); });
  document.addEventListener('keydown', function (e) {
    if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/i.test(e.target.tagName || '')) return;
    if (e.code === 'KeyZ') {
      const handled = e.shiftKey ? boardRedo() : boardUndo();
      if (handled) e.preventDefault();
    }
  });
  setTimeout(function () { if (UNDO.stack.length === 0) pushBoardUndo(true); }, 150);

  /* ---- Large tuner popover + mute while tuning ---- */
  const tp = { pop: $('#hbTunerPop'), btn: $('#hbTuner'), mute: $('#hbTpMute') };
  function positionTuner() {
    const r = tp.btn.getBoundingClientRect(), rail = $('#hbRail').getBoundingClientRect();
    const w = tp.pop.offsetWidth, M = 8;
    tp.pop.style.left = Math.round(clamp(r.left + r.width / 2 - w / 2, M, window.innerWidth - w - M)) + 'px';
    tp.pop.style.top = Math.round(rail.bottom + 6) + 'px';
  }
  function openTuner() {
    closePresetBrowser();
    tp.pop.hidden = false;
    tp.btn.setAttribute('aria-expanded', 'true');
    positionTuner();
    drawTunerPop(T && T.tuner);
  }
  function closeTuner() {
    if (tp.pop.hidden) return;
    tp.pop.hidden = true;
    tp.btn.setAttribute('aria-expanded', 'false');
  }
  function showMute(on) {
    tp.mute.setAttribute('aria-pressed', String(on));
    tp.btn.classList.toggle('is-muted', on);
    tp.pop.classList.toggle('is-muted', on);
  }
  function setTunerMute(on) {
    on = !!on;
    setGlobal('tunerMute', on);
    showMute(on);
    toast(on ? 'Output muted, tune away' : 'Output unmuted');
  }
  tp.btn.addEventListener('click', function () { if (tp.pop.hidden) openTuner(); else closeTuner(); });
  tp.mute.addEventListener('click', function () { setTunerMute(!S.tunerMute); });
  function tunerOctave(tu) {
    if (typeof tu.octave === 'number') return tu.octave;
    if (!(tu.hz > 0)) return '';
    return Math.floor(Math.round(69 + 12 * Math.log2(tu.hz / 440)) / 12) - 1;
  }
  function drawTunerPop(tu) {
    if (tp.pop.hidden) return;
    const on = !!(tu && tu.note);
    const c = on ? clamp(tu.cents || 0, -50, 50) : 0;
    $('#hbTpNote').textContent = on ? tu.note : '--';
    $('#hbTpOct').textContent = on ? String(tunerOctave(tu)) : '';
    $('#hbTpNeedle').style.left = (50 + c) + '%';
    $('#hbTpCents').textContent = on ? (c > 0.05 ? '+' : c < -0.05 ? '−' : '') + Math.abs(c).toFixed(1) + ' ¢' : '-- ¢';
    $('#hbTpHz').textContent = on && tu.hz ? tu.hz.toFixed(1) + ' Hz' : '-- Hz';
    tp.pop.classList.toggle('in-tune', on && Math.abs(c) < 3);
    tp.pop.classList.toggle('is-flat', on && c <= -3);
    tp.pop.classList.toggle('is-sharp', on && c >= 3);
  }

  /* Global dismissal */
  document.addEventListener('pointerdown', function (e) {
    if (!el.ms.hidden && !el.ms.contains(e.target) && !e.target.closest('.hb-wrench')) closeModShop();
    if (!el.pb.hidden && !el.pb.contains(e.target) && !e.target.closest('#hbPresetBtn')) closePresetBrowser();
    if (el.vault.classList.contains('is-open') && !el.vault.contains(e.target) && !e.target.closest('#hbVaultBtn,.hb-add-slot')) closeVault();
    if (!tp.pop.hidden && !tp.pop.contains(e.target) && !e.target.closest('#hbTuner')) closeTuner();
  }, true);
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    if (drag) { endDrag(true); return; }
    if (!el.ms.hidden) closeModShop();
    else if (!tp.pop.hidden) closeTuner();
    else if (!el.pb.hidden) closePresetBrowser();
    else if (el.vault.classList.contains('is-open')) closeVault();
  });
  document.addEventListener('contextmenu', function (e) {
    if (!e.target.closest('input,textarea')) e.preventDefault();
  });

  /* Toast */
  let toastT = 0;
  function toast(msg) {
    el.toast.textContent = msg;
    el.toast.classList.add('is-show');
    clearTimeout(toastT);
    toastT = setTimeout(function () { el.toast.classList.remove('is-show'); }, 1700);
  }

  /* Telemetry → meters / tuner (rAF, only when new data arrived) */
  const meterIn = $$('#hbMeterIn .hb-bar b'), meterOut = $$('#hbMeterOut .hb-bar b');
  const disp = { in: [0, 0], out: [0, 0] };
  function meterFrac(lin) {
    if (!(lin > 0)) return 0;
    const db = 20 * Math.log10(lin);
    return clamp((db + 60) / 66, 0, 1);
  }
  HB.bridge.on('telemetry', function (t) {
    T = t; tDirty = true;
    if (typeof t.expr === 'number' && !exprDrag) {
      if (t.expr < 0) { exprUi.rel = true; exprUi.midi = false; }
      else { exprUi.rel = false; exprUi.v = clamp(t.expr, 0, 1); exprUi.midi = true; }
      paintExpr();
    }
  });

  /* Live audio activity: IN/OUT jacks and each engaged pedal get .is-live while the peak is above
   * 0.02 (off below 0.012, so it does not flicker). Only class flips: the glow is a CSS opacity
   * fade on a pseudo-element, so there is no layout work per frame. */
  const ACT_ON = 0.02, ACT_OFF = 0.012;
  const actJack = { in: false, out: false };
  let actSlot = {};
  function pk2(a) { return Array.isArray(a) ? Math.max(+a[0] || 0, +a[1] || 0) : (+a || 0); }
  function syncActivity(t) {
    const iPk = pk2(t.in), oPk = pk2(t.out);
    actJack.in = iPk > (actJack.in ? ACT_OFF : ACT_ON);
    actJack.out = oPk > (actJack.out ? ACT_OFF : ACT_ON);
    el.jacks.in.classList.toggle('is-live', actJack.in);
    el.jacks.in_b.classList.toggle('is-live', actJack.in && S.flow === 'parallel');
    el.jacks.out.classList.toggle('is-live', actJack.out);
    el.jacks.out_a.classList.toggle('is-live', actJack.out && S.flow === 'parallel');
    const anySolo = order().some(function (id) { return S.slots[id].solo; });
    const prev = actSlot;
    actSlot = {}; // slots no longer on the board drop out
    $$('.hb-pedal[data-slot]', el.deck).forEach(function (p) {
      const id = +p.dataset.slot, s = S.slots[id];
      if (!s) return;
      const engaged = !s.bypass && !S.bypassAll && (!anySolo || s.solo);
      const ts = Array.isArray(t.slots) ? t.slots[id] : null;
      const lvl = !engaged ? 0 : ts ? (+ts.level || 0) : iPk;
      const on = lvl > (prev[id] ? ACT_OFF : ACT_ON);
      actSlot[id] = on;
      p.classList.toggle('is-live', on);
    });
  }
  (function frame() {
    if (tDirty && T) {
      tDirty = false;
      ['in', 'out'].forEach(function (k) {
        const src = T[k] || [0, 0], bars = k === 'in' ? meterIn : meterOut;
        for (let c = 0; c < 2; c++) {
          const f = meterFrac(src[c]);
          disp[k][c] = Math.max(f, disp[k][c] - 0.025);
          bars[c].style.transform = 'scaleX(' + (1 - disp[k][c]).toFixed(3) + ')';
        }
      });
      const tu = T.tuner, tn = $('#hbTuner');
      if (tu && tu.note) {
        $('#hbTunerNote').textContent = tu.note;
        const c = clamp(tu.cents || 0, -50, 50);
        $('#hbTunerNeedle').style.transform = 'translateX(' + (c / 50 * 17).toFixed(1) + 'px)';
        $('#hbTunerCents').textContent = (c > 0 ? '+' : '') + Math.round(c) + '\u00A2';
        tn.classList.toggle('in-tune', Math.abs(c) < 3);
      } else {
        $('#hbTunerNote').textContent = '--';
        $('#hbTunerCents').textContent = '\u00A0';
        $('#hbTunerNeedle').style.transform = 'translateX(0)';
        tn.classList.remove('in-tune');
      }
      drawTunerPop(tu);
      syncActivity(T);
      syncLatency();
      if (T.loop && !T.__mock) setLoopState({ state: T.loop.state, owner: T.loop.owner });
    }
    requestAnimationFrame(frame);
  })();

  /* ------------------------------------------------------------------ */
  /* Host → UI state                                                      */
  /* ------------------------------------------------------------------ */
  let pendingHostState = null;
  function applyHostState(st) {
    if (drag) { pendingHostState = st; return; }
    if (st.flow) S.flow = st.flow;
    if (st.quality) S.quality = st.quality;
    if (typeof st.bypassAll === 'boolean') S.bypassAll = st.bypassAll;
    if (typeof st.mix === 'number') S.mix = st.mix;
    if (typeof st.levelDb === 'number') S.level = clamp((st.levelDb - LEVEL_MIN_DB) / (LEVEL_MAX_DB - LEVEL_MIN_DB), 0, 1);
    else if (typeof st.level === 'number') S.level = st.level;
    if (typeof st.preset === 'number') S.preset = st.preset;
    if (typeof st.pickup === 'number') S.pickup = clamp(st.pickup | 0, 0, HB.PICKUPS.length - 1);
    if (typeof st.tunerMute === 'boolean') { S.tunerMute = st.tunerMute; showMute(st.tunerMute); }
    if (st.presetName != null) S.presetName = st.presetName;
    if (st.rows && st.slots) {
      const slots = {};
      const OS = { auto: 0, live: 1, hq2: 2, hq4: 3 };
      Object.keys(st.slots).forEach(function (key) {
        const h = st.slots[key], id = +key, model = HB.PEDAL_BY_ID[h.model];
        if (!model) return;
        const deep = {};
        if (h.deep) Object.keys(h.deep).forEach(function (dk) {
          let v = h.deep[dk];
          if (dk === 'os' && typeof v === 'string') v = OS[v] != null ? OS[v] : 0;
          if (typeof v === 'boolean') v = v ? 1 : 0;
          deep[dk] = v;
        });
        let files = h.files;
        /* v3 hosts send loaded user files as a top-level `assets` map (BRIDGE_CONTRACT §3). */
        const ast = st.assets && st.assets[key];
        if (!files && st.assets) files = ast ? { nam: ast.nam || undefined, ir: ast.ir || undefined } : {};
        if (!files && (h.namFile || h.irFile)) files = { nam: h.namFile || undefined, ir: h.irFile || undefined };
        if (!files && S.slots[id] && S.slots[id].model === h.model) files = S.slots[id].files;
        const base = makeSlot(id, h.model, { k: h.k, engine: h.engine, bypass: h.bypass, deep: deep, preset: h.preset, files: files });
        base.solo = !!h.solo;
        base.hold = !!h.hold;
        slots[id] = base;
      });
      S.slots = slots;
      S.rows = st.rows.map(function (r) { return r.filter(function (id) { return !!slots[id]; }).slice(0, HB.MAX_PER_ROW); });
    }
    if (modShopSlot >= 0 && !S.slots[modShopSlot]) closeModShop();
    el.deck.classList.toggle('is-bypass-all', S.bypassAll);
    render();
    if (modShopSlot >= 0) openModShop(modShopSlot);
    if (!UNDO.userEdited && UNDO.stack.length <= 1) {
      clearTimeout(UNDO.timer);
      UNDO.timer = 0;
      const snap = snapshot();
      UNDO.stack = [{ snap: snap, json: JSON.stringify(snap) }];
      UNDO.idx = 0;
      syncUndoUI();
    } else if (UNDO.userEdited) {
      pushBoardUndo(true);
    }
  }
  HB.bridge.on('state', applyHostState);
  /* Host catalog (hb_push_catalog) wins over the generated dsp-catalog.js if a
   * running plugin build is newer/older than the UI files. */
  HB.bridge.on('catalog', function (c) {
    if (!c || !Array.isArray(c.pedals)) return;
    c.pedals.forEach(function (hp) {
      const m = HB.PEDAL_BY_ID[hp.id];
      if (!m || !Array.isArray(hp.knobs)) return;
      m.knobs = hp.knobs.map(function (kn, i) {
        const old = m.knobs[i];
        const same = old && old.label === kn.name;
        return { label: kn.name, short: same ? old.short : kn.name, def: kn.def, fmt: same ? old.fmt : (/^mix$/i.test(kn.name) ? 'pct' : 'dial'), range: same ? old.range : undefined };
      });
      m.face = m.face.filter(function (i) { return i < m.knobs.length; });
      m.hidden = m.knobs.map(function (_, i) { return i; }).filter(function (i) { return m.face.indexOf(i) < 0; });
      if (Array.isArray(hp.engines) && hp.engines.length) m.engines = hp.engines.slice();
      if (Array.isArray(hp.presets)) m.presets = hp.presets.map(function (p) { return { name: p.name, engine: p.engine, k: (p.k || []).slice(0, m.knobs.length) }; });
    });
    render();
  });
  HB.bridge.on('presets', function (p) {
    if (Array.isArray(p.board) && p.board.length) {
      boardPresets = p.board.map(function (b, i) {
        const local = HB.BOARD_PRESETS[i];
        return {
          name: b.name, category: b.category || '', flow: b.flow || null,
          pickup: typeof b.pickup === 'number' ? b.pickup : (local && local.name === b.name ? local.pickup : undefined),
          slots: b.slots || (local && local.name === b.name ? local.slots : null),
        };
      });
    }
    if (p.pedal) pedalPresetNames = p.pedal;
    if (Array.isArray(p.pickups) && p.pickups.length) { HB.PICKUPS = p.pickups.slice(); buildPickupOptions(); syncPickup(); }
    if (!el.pb.hidden) renderPresetBrowser();
  });

  /* ------------------------------------------------------------------ */
  /* Boot                                                                 */
  /* ------------------------------------------------------------------ */
  let rzRaf = 0;
  function onResize() {
    cancelAnimationFrame(rzRaf);
    rzRaf = requestAnimationFrame(function () {
      fitPresetName(S.presetName || 'Custom Board');
      layout();
      if (modShopSlot >= 0) positionModShop(el.deck.querySelector('.hb-pedal[data-slot="' + modShopSlot + '"]'));
      if (el.vault.classList.contains('is-open')) renderVault();
      if (!el.pb.hidden) positionPresetBrowser();
      if (!tp.pop.hidden) positionTuner();
    });
  }
  if (window.ResizeObserver) new ResizeObserver(onResize).observe(el.stage);
  window.addEventListener('resize', onResize);

  loadBoardPreset(0, false);
  HB.bridge.send('ready', { ui: 'hypnoboard', version: 1 });
  HB.mock.start(function () {
    return { order: order(), slots: S.slots, bypassAll: S.bypassAll, level: S.level, mix: S.mix, quality: S.quality };
  });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { layout(); });

  /* Deterministic hooks for the headless geometry gate (tests/test_hb_ui_geometry.mjs). */
  window.HypnoBoard = {
    getState: snapshot,
    move: movePedal,
    add: addPedal,
    remove: removePedal,
    duplicate: duplicatePedal,
    openModShop: openModShop,
    closeModShop: closeModShop,
    openVault: openVault,
    closeVault: closeVault,
    loadPreset: function (i) { loadBoardPreset(i); },
    setEngine: function (id, e) { const m = S.slots[id] && modelOf(id); if (m) { setEngine(id, clamp(e | 0, 0, m.engines.length - 1)); S.slots[id].preset = -1; } },
    openPresetBrowser: openPresetBrowser,
    closePresetBrowser: closePresetBrowser,
    setPickup: function (v) { setGlobal('pickup', clamp(v | 0, 0, HB.PICKUPS.length - 1)); },
    setFlow: function (f) { setGlobal('flow', f); },
    cables: function () { return lastConnections.slice(); },
    bridgeLog: function () { return HB.bridge.log.slice(); },
    /* Iteration 3 */
    setKnob: function (slot, ki, v) { setKnob(slot, ki, v); },
    setSlotFile: function (slot, kind, name) { applyFile({ slot: slot, kind: kind, name: name, ok: true }); },
    ab: function (which) { abSelect(which); return AB.cur; },
    abStore: abStore,
    abState: function () { return { cur: AB.cur, A: !!AB.A, B: !!AB.B }; },
    openTuner: openTuner,
    closeTuner: closeTuner,
    setTunerMute: setTunerMute,
    /* Iteration 4 */
    setDeck: function (id) { return setDeck(id, true); },
    deck: function () { return el.app.dataset.deck; },
    saveUserPreset: saveUserPreset,
    userPresets: function () { return JSON.parse(JSON.stringify(userPresets)); },
    loadUserPreset: function (name) { const u = userPresets.filter(function (x) { return x.name === name; })[0]; if (u) loadUserBoard(u); return !!u; },
    exportBoard: exportBoard,
    importBoard: importBoard,
    /* Iteration 5 */
    favorites: function () { return favs.slice(); },
    toggleFavorite: function (key, on) { const r = toggleFav(key, on); if (!el.pb.hidden) renderPresetBrowser(); return r; },
    setFavoritesOnly: function (on) { pbFavOnly = !!on; if (!el.pb.hidden) renderPresetBrowser(); return pbFavOnly; },
    inspire: inspire,
    inspireRig: inspireRig,
    stepPreset: stepPreset,
    /* Iteration 6 */
    setCable: function (id) { return setCable(id, true); },
    /* Iteration 7 — expression pedal (CC#11). value -1 releases. */
    setExpression: setExpression,
    expression: function () { return { value: exprUi.rel ? -1 : exprUi.v, midi: exprUi.midi }; },
    cable: function () { return el.app.dataset.cable; },
    setVaultQuery: function (q) { vaultQuery = String(q || ''); el.vaultSearch.value = vaultQuery; if (el.vault.classList.contains('is-open')) renderVault(); return vaultList().map(function (p) { return p.id; }); },
    activity: function () { return { in: actJack.in, out: actJack.out, slots: Object.keys(actSlot).filter(function (k) { return actSlot[k]; }).map(Number) }; },
  };
})();
