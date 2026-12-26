/* Hypnomix · Arrangement Locators / Cue Markers (Ableton Live 12 style: Set, Prev, Next).
   Locators live on S.session.locators as [{ id, beat, name, locationId?, real? }], sorted by beat.
   Every mutation (add, rename, remove) commits as a single reversible undo step via HX.commit and
   wires to the engine's markers_* MCP tools when connected (logging mock calls in Demo mode). */
(function () {
  'use strict';
  const HX = window.HX;
  const S = HX.S;
  const h = HX.h;

  const EPS = 1e-4;
  let seq = 1;
  let locMenu = null;

  function ensure() {
    if (!S.session) return [];
    if (!Array.isArray(S.session.locators)) S.session.locators = [];
    /* a session file with an empty slot or a locator without a usable beat would crash every sort and draw */
    if (S.session.locators.some((l) => !l || typeof l !== 'object' || !Number.isFinite(Number(l.beat)))) {
      S.session.locators = S.session.locators.filter((l) => l && typeof l === 'object');
      S.session.locators.forEach((l) => { const b = Number(l.beat); l.beat = Number.isFinite(b) ? Math.max(0, b) : 0; });
    }
    return S.session.locators;
  }

  function sortLocators(list) {
    list.sort((a, b) => ((Number(a.beat) || 0) - (Number(b.beat) || 0)) || String(a.id).localeCompare(String(b.id)));
    return list;
  }

  function hasTool(name) {
    const tools = HX.mcp && HX.mcp.tools;
    if (!tools) return false;
    if (Array.isArray(tools)) return tools.includes(name);
    if (typeof tools.has === 'function') return tools.has(name);
    return !!tools[name];
  }

  function beatToBarBeat(totalBeat) {
    /* totalBeat counts quarter notes; the bar/beat the engine wants counts the signature's own beats
       (6/8: a bar is 3 quarter notes long and holds 6 eighth-note beats) */
    const sig = (S.session && (S.session.sig || S.session.meter || S.session.timeSig)) || [4, 4];
    let num = Array.isArray(sig) ? Number(sig[0]) : 4;
    let den = Array.isArray(sig) ? Number(sig[1]) : 4;
    if (!(Number.isFinite(num) && num > 0)) num = 4;
    if (!(Number.isFinite(den) && den > 0)) den = 4;
    const bpbQ = (num * 4) / den;
    const b = Math.max(0, Number(totalBeat) || 0);
    if (HX.grid && HX.grid.map && typeof HX.grid.where === 'function') {   /* a tempo map: its bars, not equally long ones */
      const at = HX.grid.where(b);
      return { bar: at.bar, beat: Math.round((at.beat + at.part) * 10000) / 10000 };
    }
    let bar = Math.floor(b / bpbQ + 1e-9) + 1;
    let beat = Math.round((Math.max(0, b - (bar - 1) * bpbQ) * (den / 4) + 1) * 10000) / 10000;
    if (beat >= num + 1) { bar += 1; beat = 1; }
    if (beat < 1) beat = 1;
    return { bar, beat };
  }

  function nextDefaultName(list) {
    const used = new Set(list.map((l) => l.name));
    let n = list.length + 1;
    while (used.has('Locator ' + n)) n++;
    return 'Locator ' + n;
  }

  function touchArrange() {
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.emit) HX.emit('locators');
  }

  function findById(id) {
    return ensure().find((l) => l.id === id) || null;
  }

  function logMock(tool, args) {
    if (HX.log) HX.log('mock', tool + ' ' + JSON.stringify(args));
  }

  function syncLocationId(locKey, locationId, op, v) {
    const cur = findById(locKey);
    if (cur) { cur.locationId = locationId; cur.real = true; }
    if (v && typeof v === 'object') { v.locationId = locationId; v.real = true; }
    if (op) {
      if (op.after && typeof op.after === 'object') { op.after.locationId = locationId; op.after.real = true; }
      if (op.before && typeof op.before === 'object' && op.before.id === locKey) { op.before.locationId = locationId; op.before.real = true; }
    }
    const stacks = [].concat(S.history || [], S.future || []);
    for (const entry of stacks) {
      for (const o of (entry && entry.ops) || []) {
        if (!o || o.key !== locKey) continue;
        if (o.after && typeof o.after === 'object') { o.after.locationId = locationId; o.after.real = true; }
        if (o.before && typeof o.before === 'object') { o.before.locationId = locationId; o.before.real = true; }
      }
    }
  }

  function findLocationId(op, loc) {
    if (loc && loc.locationId != null) return loc.locationId;
    if (op) {
      const cur = findById(op.key);
      if (cur && cur.locationId != null) return cur.locationId;
      if (op.after && typeof op.after === 'object' && op.after.locationId != null) return op.after.locationId;
      if (op.before && typeof op.before === 'object' && op.before.locationId != null) return op.before.locationId;
      const stacks = [].concat(S.history || [], S.future || []);
      for (const entry of stacks) {
        for (const o of (entry && entry.ops) || []) {
          if (!o || o.key !== op.key) continue;
          if (o.after && typeof o.after === 'object' && o.after.locationId != null) return o.after.locationId;
          if (o.before && typeof o.before === 'object' && o.before.locationId != null) return o.before.locationId;
        }
      }
    }
    return null;
  }

  function matchesSectionForLocator(sec, loc) {
    if (!sec || !loc) return false;
    if (sec.locatorId && loc.id && sec.locatorId === loc.id) return true;
    if (Math.abs(Number(sec.start) - Number(loc.beat)) > 1e-4) return false;
    const secName = String(sec.name || '').trim();
    const locName = String(loc.name || '').trim();
    if (!secName || !locName) return !!loc.autoSection;
    if (secName === locName) return true;
    if (sec.scale && locName === secName + ' (' + sec.scale + ')') return true;
    if (loc.autoSection && locName.replace(/\s*\([^)]*\)\s*$/, '').trim() === secName) return true;
    return false;
  }

  async function sendAdd(loc, op) {
    const bbt = beatToBarBeat(loc.beat);
    const args = { name: loc.name, bar: bbt.bar, beat: bbt.beat };
    if (!HX.mcp || !HX.mcp.connected) { logMock('markers_add', args); return; }
    if (!hasTool('markers_add')) return;
    const res = await HX.mcp.call('markers_add', args);
    if (res && res.locationId != null) {
      syncLocationId(loc.id, res.locationId, op, loc);
    }
    return res;
  }

  async function markerMissingInEngine(locationId, name) {
    if (!hasTool('markers_list')) return false;
    try {
      const ml = await HX.mcp.call('markers_list', {}, { quiet: true });
      const list = (ml && (ml.markers || ml.locations || ml)) || [];
      if (!Array.isArray(list)) return false;
      return !list.some((m) => (locationId != null && m.locationId === locationId) || (name && m.name === name));
    } catch (_) {
      return false;
    }
  }

  async function sendDelete(loc, op) {
    if (!loc && !op) return;
    const cur = op ? findById(op.key) : null;
    const targetName = (cur && cur.name) || (loc && loc.name) || '';
    if (!HX.mcp || !HX.mcp.connected) {
      logMock('markers_delete_by_name', { name: targetName });
      return;
    }
    const lid = findLocationId(op, loc);
    if (lid != null && hasTool('markers_delete_by_location_id')) {
      try {
        return await HX.mcp.call('markers_delete_by_location_id', { locationId: lid });
      } catch (err) {
        if (await markerMissingInEngine(lid, targetName)) return null;
        throw err;
      }
    }
    if (hasTool('markers_delete_by_name')) {
      try {
        return await HX.mcp.call('markers_delete_by_name', { name: targetName });
      } catch (err) {
        if (await markerMissingInEngine(null, targetName)) return null;
        throw err;
      }
    }
  }

  async function sendRename(op, newName) {
    const loc = findById(op.key);
    const oldName = newName === op.after ? op.before : op.after;
    if (!HX.mcp || !HX.mcp.connected) {
      logMock('markers_rename_by_name', { name: oldName, newName });
      return;
    }
    const lid = findLocationId(op, loc);
    if (lid != null && hasTool('markers_rename_by_location_id')) {
      return HX.mcp.call('markers_rename_by_location_id', { locationId: lid, newName });
    }
    if (hasTool('markers_rename_by_name')) {
      return HX.mcp.call('markers_rename_by_name', { name: oldName, newName });
    }
  }

  /* ── undoable op handlers registered on HX.opHandlers ── */
  const handlers = (HX.opHandlers = HX.opHandlers || {});

  handlers.locatorAdd = {
    get: (op) => findById(op.key),
    apply: (op, v) => {
      const list = ensure();
      const idx = list.findIndex((l) => l.id === op.key);
      if (v) {
        const copy = Object.assign({}, v);
        if (idx >= 0) list[idx] = copy;
        else list.push(copy);
        sortLocators(list);
      } else if (idx >= 0) {
        list.splice(idx, 1);
      }
      touchArrange();
    },
    send: (op, v) => (v ? sendAdd(v, op) : sendDelete(op.after, op)),
  };

  handlers.locatorRename = {
    get: (op) => { const l = findById(op.key); return l ? l.name : undefined; },
    apply: (op, v) => {
      const l = findById(op.key);
      if (l) l.name = String(v);
      touchArrange();
    },
    send: (op, v) => sendRename(op, v),
  };

  handlers.locatorRemove = {
    get: (op) => findById(op.key),
    apply: (op, v) => {
      const list = ensure();
      const idx = list.findIndex((l) => l.id === op.key);
      if (v) {
        const copy = Object.assign({}, v);
        if (idx >= 0) list[idx] = copy;
        else list.push(copy);
        sortLocators(list);
        if (S.session && Array.isArray(op._removedSections) && op._removedSections.length) {
          if (!Array.isArray(S.session.sections)) S.session.sections = [];
          for (const sec of op._removedSections) {
            if (!S.session.sections.some((x) => x.name === sec.name && Math.abs(x.start - sec.start) <= 1e-4)) {
              S.session.sections.push(Object.assign({}, sec));
            }
          }
          S.session.sections.sort((a, b) => (Number(a && a.start) || 0) - (Number(b && b.start) || 0));
        }
      } else {
        const removedLoc = idx >= 0 ? list[idx] : (op.before || { id: op.key });
        if (idx >= 0) list.splice(idx, 1);
        if (S.session && Array.isArray(S.session.sections) && removedLoc) {
          const goneSecs = S.session.sections.filter((sec) => sec && matchesSectionForLocator(sec, removedLoc));
          if (goneSecs.length) {
            op._removedSections = goneSecs.map((sec) => Object.assign({}, sec));
            S.session.sections = S.session.sections.filter((sec) => !matchesSectionForLocator(sec, removedLoc));
          }
        }
      }
      touchArrange();
    },
    send: (op, v) => (v ? sendAdd(v, op) : sendDelete(op.before, op)),
  };

  /* ── context menu for right-click on a ruler flag ── */
  function closeMenu() {
    if (!locMenu) return;
    document.removeEventListener('pointerdown', locMenu._down, true);
    document.removeEventListener('keydown', locMenu._key, true);
    const prev = locMenu._prev;
    locMenu.remove();
    locMenu = null;
    if (prev && prev.isConnected !== false && prev.focus) { try { prev.focus(); } catch (_) {} }
  }

  function openMenu(loc, x, y) {
    closeMenu();
    if (!loc || !h || typeof document === 'undefined') return;
    const prev = document.activeElement;
    const items = [
      { label: 'Jump to ' + loc.name, run: () => L.jumpTo(loc.id) },
      { label: 'Loop to Next Locator', run: () => L.loopBetween(loc.id) },
      { label: 'Rename…', run: async () => {
        const ans = typeof HX.promptDialog === 'function'
          ? await HX.promptDialog({ title: 'Rename Locator', label: 'Locator name:', value: loc.name, confirmLabel: 'Rename' })
          : (typeof prompt === 'function' ? prompt('Rename locator:', loc.name) : null);
        const nm = ans != null ? String(ans).trim() : '';
        if (nm && nm !== loc.name) L.rename(loc.id, nm);
      } },
      { label: 'Delete', run: () => L.remove(loc.id) },
    ];
    const btns = items.map((it) => h('button.clip-menu-item', {
      type: 'button',
      role: 'menuitem',
      onclick: () => { closeMenu(); it.run(); },
    }, it.label));
    const iw = typeof innerWidth === 'number' ? innerWidth : 800;
    const ih = typeof innerHeight === 'number' ? innerHeight : 600;
    const menu = h('div.clip-menu', {
      role: 'menu',
      'aria-label': 'Locator ' + loc.name + ' actions',
      style: { left: Math.min(x, Math.max(8, iw - 180)) + 'px', top: Math.min(y, Math.max(8, ih - 120)) + 'px' },
    }, btns);
    menu._prev = prev;
    menu._down = (ev) => { if (!menu.contains(ev.target)) closeMenu(); };
    menu._key = (ev) => {
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeMenu(); return; }
      if (ev.key === 'Tab') { closeMenu(); return; }
      if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
        ev.preventDefault(); ev.stopPropagation();
        const i = btns.indexOf(document.activeElement);
        btns[(i + (ev.key === 'ArrowDown' ? 1 : -1) + btns.length) % btns.length].focus();
      }
    };
    locMenu = menu;
    document.body.append(menu);
    document.addEventListener('pointerdown', menu._down, true);
    document.addEventListener('keydown', menu._key, true);
    if (btns[0]) btns[0].focus();
  }

  /* ── ruler geometry: flags sit in the top section/locator band (TOP_OVW .. TOP_OVW + TOP_SEC) ── */
  const FLAG_W = 8;
  const FLAG_H = 10;

  function flagRect(loc, X, topOvw) {
    const x = Math.round(X(loc.beat));
    const labelW = Math.min(96, Math.max(24, String(loc.name || '').length * 6 + 10));
    return { x, y: topOvw + 2, w: FLAG_W + labelW, h: FLAG_H + 3 };
  }

  const L = (HX.locators = {
    list() {
      return sortLocators(ensure());
    },

    add(beat, name) {
      if (!S.session) return Promise.resolve(null);
      const list = ensure();
      const rawBeat = beat == null ? (HX.pos ? HX.pos() : 0) : Number(beat);
      const b = Math.max(0, isFinite(rawBeat) ? rawBeat : 0);
      const cleanName = (name != null && String(name).trim()) ? String(name).trim() : nextDefaultName(list);
      const id = 'loc-' + Date.now().toString(36) + '-' + (seq++);
      const loc = { id, beat: b, name: cleanName };
      return HX.commit('Add locator ' + cleanName, [{ param: 'locatorAdd', key: id, before: null, after: loc }]);
    },

    rename(id, name) {
      const loc = findById(id);
      const cleanName = name != null ? String(name).trim() : '';
      if (!loc || !cleanName || cleanName === loc.name) return Promise.resolve();
      return HX.commit('Rename locator ' + loc.name + ' to ' + cleanName, [
        { param: 'locatorRename', key: id, before: loc.name, after: cleanName },
      ]);
    },

    remove(id) {
      const loc = findById(id);
      if (!loc) return Promise.resolve();
      return HX.commit('Delete locator ' + loc.name, [
        { param: 'locatorRemove', key: id, before: Object.assign({}, loc), after: null },
      ]);
    },

    jumpTo(id) {
      const loc = findById(id);
      if (!loc) return null;
      if (HX.locate) HX.locate(loc.beat);
      return loc;
    },

    jumpPrev() {
      const list = sortLocators(ensure());
      if (!list.length) return null;
      const cur = HX.pos ? HX.pos() : 0;
      let target = null;
      for (let i = list.length - 1; i >= 0; i--) {
        if (list[i].beat < cur - EPS) { target = list[i]; break; }
      }
      if (target && HX.locate) HX.locate(target.beat);
      return target;
    },

    jumpNext() {
      const list = sortLocators(ensure());
      if (!list.length) return null;
      const cur = HX.pos ? HX.pos() : 0;
      const target = list.find((l) => l.beat > cur + EPS) || null;
      if (target && HX.locate) HX.locate(target.beat);
      return target;
    },

    /* Ableton Live 12 parity: Loop Between Locators (selected locator → next locator or session end) */
    loopBetween(id) {
      const list = sortLocators(ensure());
      const idx = list.findIndex((l) => l.id === id);
      if (idx < 0 || !S.session) return null;
      const start = list[idx].beat;
      const next = list[idx + 1];
      /* a missing or broken song length must not make a NaN loop */
      const songLen = Number(S.session.lengthBeats);
      const fallbackEnd = Math.max(start + 4, Number.isFinite(songLen) && songLen > 0 ? songLen : start + 16);
      const end = next && next.beat > start + EPS ? next.beat : fallbackEnd;
      if (end <= start + EPS) return null;
      if (!S.session.loop) S.session.loop = { on: true, start, end };
      else {
        S.session.loop.start = start;
        S.session.loop.end = end;
        S.session.loop.on = true;
      }
      if (typeof HX.setLoopRange === 'function') HX.setLoopRange(start, end, true);
      if (typeof HX.locate === 'function') HX.locate(start);
      if (HX.emit) HX.emit('transport');
      touchArrange();
      if (HX.toast) HX.toast('Looping ' + list[idx].name + (next ? ' → ' + next.name : ' → End'));
      return { start, end, from: list[idx], to: next || null };
    },

    /* Sync lightweight DOM .locator-flag buttons in the ruler overlay so MIDI Map & Key Map can target locators */
    syncMapTargets(container, X, topOvw, topSec) {
      if (!container || !h || typeof document === 'undefined') return;
      const list = sortLocators(ensure());
      if (container.replaceChildren) container.replaceChildren();
      else container.innerHTML = '';
      const w = container.clientWidth || 1600;
      for (const loc of list) {
        const r = flagRect(loc, X, topOvw);
        if (!Number.isFinite(r.x) || r.x < -120 || r.x > w + 20) continue;
        const btn = h('button.locator-flag', {
          type: 'button',
          'data-locator-id': loc.id,
          'data-midi-target': 'locator:' + loc.id,
          'data-target-kind': 'locator',
          'data-param': loc.id,
          'data-label': 'Locator: ' + loc.name,
          'aria-label': 'Jump to locator ' + loc.name,
          title: loc.name + ' (click to jump · right-click for menu · MIDI/Key mappable)',
          style: {
            left: Math.max(0, r.x) + 'px',
            top: Math.max(0, r.y) + 'px',
            width: Math.max(16, r.w) + 'px',
            height: Math.max(12, Math.min(topSec || 18, r.h)) + 'px',
          },
          onclick: (ev) => { ev.stopPropagation(); L.jumpTo(loc.id); },
          oncontextmenu: (ev) => { ev.preventDefault(); ev.stopPropagation(); openMenu(loc, ev.clientX, ev.clientY); },
        }, loc.name);
        container.append(btn);
      }
    },

    hitAt(x, y, X, topOvw, topSec) {
      if (y < topOvw || y > topOvw + topSec) return null;
      const list = sortLocators(ensure());
      for (let i = list.length - 1; i >= 0; i--) {
        const r = flagRect(list[i], X, topOvw);
        if (x >= r.x - 3 && x <= r.x + r.w && y >= r.y - 2 && y <= r.y + r.h + 2) return list[i];
      }
      return null;
    },

    draw(ctx, w, X, topOvw, topSec, colors) {
      const list = sortLocators(ensure());
      if (!list.length) return;
      const acc = (colors && colors['--acc']) || '#f5a623';
      const bg = (colors && colors['--bg0']) || '#161618';
      const tx = (colors && colors['--tx0']) || '#ffffff';
      const uiFont = HX.css ? HX.css('--ui') : 'sans-serif';
      ctx.save();
      ctx.font = '600 9.5px ' + uiFont;
      ctx.textBaseline = 'middle';
      for (const loc of list) {
        const x = Math.round(X(loc.beat)) + 0.5;
        if (!Number.isFinite(x) || x < -110 || x > w + 12) continue;
        const y0 = topOvw + 2;
        const yMid = y0 + FLAG_H / 2;
        // Ableton-style triangular locator flag pointing right
        ctx.fillStyle = acc;
        ctx.beginPath();
        ctx.moveTo(x, y0);
        ctx.lineTo(x + FLAG_W, yMid);
        ctx.lineTo(x, y0 + FLAG_H);
        ctx.closePath();
        ctx.fill();
        // stem down to the bottom of the section band
        ctx.fillRect(x - 0.5, y0, 1, Math.max(FLAG_H, topSec - 3));
        // compact name pill beside the flag
        const label = String(loc.name || '');
        if (label) {
          const maxPillW = 144;
          const tw = Math.min(maxPillW, Math.ceil(ctx.measureText(label).width) + 8);
          ctx.fillStyle = bg;
          ctx.globalAlpha = 0.88;
          ctx.fillRect(x + FLAG_W + 1, y0, tw, FLAG_H + 1);
          ctx.globalAlpha = 1;
          ctx.fillStyle = tx;
          ctx.save();
          ctx.beginPath();
          ctx.rect(x + FLAG_W + 1, y0, tw, FLAG_H + 1);
          ctx.clip();
          ctx.fillText(label, x + FLAG_W + 4, yMid + 0.5);
          ctx.restore();
        }
      }
      ctx.restore();
    },

    openMenu,
    closeMenu,
  });
})();
