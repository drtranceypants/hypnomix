/* HypnoMix · group tracks, as in Live: on the engine a group is a route group plus its bus, made together
   (group_create). Here the bus is the group's header: it sits right above its tracks, folds them away (▸ / ▾,
   saved with the session: group_set folded), and its fader is the group fader (an ordinary fader on the bus).
   Members are indented under it. "Group…" (Arrangement tools, ⌘G) makes one from tracks you tick, "Ungroup" on the
   header undoes it; both ask first, because the engine keeps routing out of its undo history.
   Hooks elsewhere are one line each: arrange.js (rows, headers), mixer.js (strips), app.js/index.html (load). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const G = (HX.groups = { list: [], byBus: new Map(), byMember: new Map() });
  const POLL_MS = 3000;
  const FOLD_STORE_KEY = 'hx.groups.folded';
  let sig = '', timer = null, busy = false;
  let userToggled = new Set();
  /* readGen counts session changes: a group list asked for before one must not be laid onto the next session.
     readAgain: a read asked for while one was running runs once that one ends, instead of being dropped. */
  let readGen = 0, readAgain = false;
  /* an engine error is not always an Error object: never show "undefined" */
  const errMsg = (e) => String((e && e.message) || e || 'unknown error');

  function sessionFoldKey() {
    return (S.session && (S.session.path || S.session.name)) || 'default';
  }
  function loadFoldStore() {
    try {
      if (typeof localStorage === 'undefined') return {};
      return JSON.parse(localStorage.getItem(FOLD_STORE_KEY) || '{}') || {};
    } catch (_) { return {}; }
  }
  function readSavedFold(g, loaded) {
    if (!g) return undefined;
    const store = loaded || loadFoldStore();
    const perSess = store[sessionFoldKey()];
    if (!perSess || typeof perSess !== 'object') return undefined;
    if (g.groupId && perSess[g.groupId] !== undefined) return !!perSess[g.groupId];
    if (g.busId && perSess[g.busId] !== undefined) return !!perSess[g.busId];
    if (g.name && perSess[g.name] !== undefined) return !!perSess[g.name];
    return undefined;
  }
  function saveFoldPref(g, folded) {
    if (!g) return;
    try {
      if (typeof localStorage === 'undefined') return;
      const store = loadFoldStore();
      const sk = sessionFoldKey();
      const perSess = (store[sk] && typeof store[sk] === 'object') ? store[sk] : {};
      if (g.groupId) perSess[g.groupId] = !!folded;
      if (g.busId) perSess[g.busId] = !!folded;
      if (g.name) perSess[g.name] = !!folded;
      store[sk] = perSess;
      localStorage.setItem(FOLD_STORE_KEY, JSON.stringify(store));
    } catch (_) {}
  }

  G.ofMember = (t) => (t && G.byMember.get(t.id)) || null;
  G.ofBus = (t) => (t && G.byBus.get(t.id)) || null;
  G.members = function (t) {
    const g = t && t.groupId ? t : G.ofBus(t);
    return g ? (g.members || []).map((m) => HX.track(m.trackId)).filter(Boolean) : [];
  };
  /* Walk ancestor groups (supports nested groups while guarding against cycles) */
  G.ancestors = function (t) {
    const out = [];
    const seen = new Set();
    let cur = t;
    while (cur) {
      const parent = G.ofMember(cur);
      if (!parent || seen.has(parent.groupId)) break;
      seen.add(parent.groupId);
      out.push(parent);
      cur = parent.busId ? HX.track(parent.busId) : null;
    }
    return out;
  };
  G.depth = function (t) { return G.ancestors(t).length; };
  G.isAncestor = function (maybeAncGroup, targetTrackOrId) {
    if (!maybeAncGroup) return false;
    const t = typeof targetTrackOrId === 'string' ? HX.track(targetTrackOrId) : targetTrackOrId;
    if (!t) return false;
    if (maybeAncGroup.busId && String(t.id) === String(maybeAncGroup.busId)) return true;
    return G.ancestors(t).some((g) => g.groupId === maybeAncGroup.groupId);
  };
  /* solo and mute on a group bus are set and cleared on its members (recursively for nested groups) in one undo step */
  G.withMembers = function (op, after) {
    if (op.param !== 'solo' && op.param !== 'mute') return [];
    const rootG = G.ofBus(HX.track(op.trackId)); if (!rootG) return [];
    const out = [];
    const seen = new Set([op.trackId]);
    const walk = (g) => {
      for (const m of g.members || []) {
        const tr = HX.track(m.trackId);
        if (!tr || seen.has(tr.id)) continue;
        seen.add(tr.id);
        out.push({ trackId: tr.id, param: op.param, before: tr[op.param], after });
        const sub = G.ofBus(tr);
        if (sub) walk(sub);
      }
    };
    walk(rootG);
    return out;
  };
  G.hidden = (t) => G.ancestors(t).some((g) => !!(g && g.folded && g.busId));
  G.available = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.has === 'function' && HX.mcp.has('group_list') && HX.mcp.has('group_create'));
  /* a track folded away is never the selected one: move selection to the topmost visible ancestor group header */
  G.keepVisible = function () {
    const t = S.ui ? HX.track(S.ui.trackId) : null;
    if (!t || !G.hidden(t)) return;
    const ancs = G.ancestors(t);
    let pick = null;
    for (let i = ancs.length - 1; i >= 0; i--) {
      const bus = ancs[i].busId ? HX.track(ancs[i].busId) : null;
      if (bus && !G.hidden(bus)) { pick = bus; break; }
    }
    if (pick) HX.select(pick.id);
  };

  /* group_list → which strips are buses and members; supports nested groups by placing each group's full subtree contiguously */
  function apply(groups) {
    G.list = groups; G.byBus = new Map(); G.byMember = new Map();
    for (const g of groups) {
      if (!g) continue;
      if (g.busId) G.byBus.set(g.busId, g);
      for (const m of g.members || []) if (m && m.trackId) G.byMember.set(m.trackId, g);
    }
    const s = S.session; if (!s) return;
    /* a session read without these lists (a new or template session) must not stop the groups being shown */
    if (!Array.isArray(s.tracks)) s.tracks = [];
    if (!Array.isArray(s.returns)) s.returns = [];
    for (const t of HX.allTracks()) { if (t.isGroup && !G.byBus.has(t.id)) { t.isGroup = false; if (t.kind === 'bus') { s.tracks = s.tracks.filter((x) => x !== t); s.returns.push(t); t.isReturn = true; } } }
    /* Move every group bus out of s.returns into s.tracks first */
    for (const g of groups) {
      if (!g || !g.busId) continue;
      const memberIds = new Set((g.members || []).filter(Boolean).map((m) => m.trackId));
      const i = s.returns.findIndex((t) => t && t.id === g.busId);
      if (i >= 0) {
        const [b] = s.returns.splice(i, 1);
        const j = s.tracks.findIndex((t) => memberIds.has(t.id));
        s.tracks.splice(j < 0 ? s.tracks.length : j, 0, b);
      }
      const b = HX.track(g.busId);
      if (b) { b.isGroup = true; b.isReturn = false; }
    }
    /* Sort groups deepest-first so inner sub-groups assemble their contiguous block before outer groups place them */
    const ordered = groups.slice().sort((a, b) => {
      const da = a.busId ? G.depth(HX.track(a.busId)) : 0;
      const db = b.busId ? G.depth(HX.track(b.busId)) : 0;
      return db - da;
    });
    const collectSubtreeIds = (g, seen) => {
      const ids = new Set();
      const vis = seen || new Set();
      if (!g || vis.has(g.groupId)) return ids;
      vis.add(g.groupId);
      for (const m of g.members || []) {
        if (!m || !m.trackId) continue;
        ids.add(m.trackId);
        const sub = G.byBus.get(m.trackId);
        if (sub) {
          for (const cid of collectSubtreeIds(sub, vis)) ids.add(cid);
        }
      }
      return ids;
    };
    for (const g of ordered) {
      if (!g.busId) continue;
      const b = HX.track(g.busId);
      if (!b) continue;
      const subtreeIds = collectSubtreeIds(g);
      const bIdx = s.tracks.indexOf(b);
      if (bIdx >= 0 && subtreeIds.size > 0) {
        const membersInOrder = s.tracks.filter((t) => t !== b && subtreeIds.has(t.id));
        if (membersInOrder.length > 0) {
          s.tracks = s.tracks.filter((t) => t === b || !subtreeIds.has(t.id));
          const newBIdx = s.tracks.indexOf(b);
          if (newBIdx >= 0) s.tracks.splice(newBIdx + 1, 0, ...membersInOrder);
          if (membersInOrder[0].color && !(HX.liveEngine && HX.liveEngine.rememberedColour && HX.liveEngine.rememberedColour(b.id))) b.color = membersInOrder[0].color;
        }
      }
    }
  }
  const signature = (groups) => JSON.stringify(groups.map((g) => [g.groupId, g.name, g.busId, g.folded, !!g.gain, !!g.relative, !!g.mute, !!g.solo, (g.members || []).map((m) => m.trackId)]));

  G.read = async function () {
    if (!G.available() || !S.session) return false;
    if (busy) { readAgain = true; return false; }
    busy = true;
    const gen = readGen;
    try {
      const r = await HX.liveEngine.quiet('group_list');
      if (gen !== readGen) { readAgain = true; return false; }   /* the session changed while the engine answered */
      const groups = ((r && Array.isArray(r.groups) && r.groups) || []).filter((g) => g && typeof g === 'object').map(G.norm);
      const foldStore = loadFoldStore();   /* read the saved folds once per read, not once per group */
      /* Read per-group initial fold state from engine metadata (groupFolded), honoring saved user
         localStorage preferences and explicit in-session toggles, defaulting to folded otherwise. */
      const metaFolded = HX.liveEngine && HX.liveEngine.meta && HX.liveEngine.meta.groupFolded;
      for (const g of groups) {
        if (!g.busId || (g.members || []).length === 0) continue;
        if (userToggled.has(g.groupId)) {
          const prev = G.list.find((x) => x.groupId === g.groupId);
          if (prev) g.folded = !!prev.folded;
          continue;
        }
        const saved = readSavedFold(g, foldStore);
        if (saved !== undefined) {
          g.folded = !!saved;
        } else if (metaFolded && typeof metaFolded === 'object') {
          if (g.busId && metaFolded[g.busId] !== undefined) g.folded = !!metaFolded[g.busId];
          else if (g.groupId && metaFolded[g.groupId] !== undefined) g.folded = !!metaFolded[g.groupId];
          else if (g.name && metaFolded[g.name] !== undefined) g.folded = !!metaFolded[g.name];
          else g.folded = true;
        } else {
          g.folded = true;
        }
      }
      const s2 = signature(groups);
      if (s2 === sig && groups.every((g) => !g.busId || (HX.track(g.busId) || {}).isGroup)) return false;
      sig = s2;
      apply(groups);
      G.keepVisible();
      HX.emit('session-light'); if (HX.arrange) HX.arrange.dirty = true;
      return true;
    } catch (e) { return false; } finally {
      busy = false;
      if (readAgain) { readAgain = false; setTimeout(() => { G.read(); }, 0); }
    }
  };
  function poll() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!(HX.T && HX.T.playing) && (typeof document === 'undefined' || !document.hidden)) await G.read();
      if (HX.mcp.connected) poll();
    }, POLL_MS);
  }
  HX.on('session', () => { readGen++; sig = ''; userToggled = new Set(); G.list = []; G.byBus = new Map(); G.byMember = new Map(); if (G.available()) { G.read(); poll(); } addTool(); });
  HX.on('live', () => { if (G.available()) { G.read(); poll(); } else clearTimeout(timer); addTool(); });

  /* ── fold / unfold: the route group's hidden flag, so it is saved with the session ── */
  G.fold = async function (g, folded) {
    if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
    userToggled.add(g.groupId);
    saveFoldPref(g, !!folded);
    const was = g.folded; g.folded = !!folded;
    if (folded) G.keepVisible();
    HX.emit('session-light'); if (HX.arrange) HX.arrange.dirty = true;
    if (!HX.mcp || !HX.mcp.connected) return true;
    try {
      const r = await HX.mcp.call('group_set', { group_id: g.groupId, folded: !!folded });
      if (r && r.group && typeof r.group.folded === 'boolean') g.folded = r.group.folded;
    } catch (e) { g.folded = was; saveFoldPref(g, !!was); HX.toast('Fold: ' + ((e && e.message) || e), 3600); }
    sig = ''; HX.emit('session-light'); if (HX.arrange) HX.arrange.dirty = true;
    return true;
  };
  G.toggleFold = function (busOrGroup) {
    const g = typeof busOrGroup === 'string'
      ? (G.byBus.get(busOrGroup) || G.list.find((x) => x.groupId === busOrGroup))
      : (busOrGroup && busOrGroup.groupId ? busOrGroup : G.ofBus(busOrGroup));
    if (!g) return Promise.resolve(false);
    return G.fold(g, !g.folded);
  };
  G.foldAll = async function (foldedBool) {
    if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    const target = !!foldedBool;
    const targets = G.list.filter((g) => g && g.busId && (g.members || []).length > 0);
    if (!targets.length) return false;
    for (const g of targets) {
      userToggled.add(g.groupId);
      saveFoldPref(g, target);
      g.folded = target;
    }
    if (target) G.keepVisible();
    HX.emit('session-light'); if (HX.arrange) HX.arrange.dirty = true;
    if (HX.mcp && HX.mcp.connected) {
      for (const g of targets) {
        try {
          const r = await HX.mcp.call('group_set', { group_id: g.groupId, folded: target });
          if (r && r.group && typeof r.group.folded === 'boolean') g.folded = r.group.folded;
        } catch (e) {}
      }
      sig = ''; HX.emit('session-light'); if (HX.arrange) HX.arrange.dirty = true;
    }
    return true;
  };

  /* ── group shared flags (VCA-like linking) and member add / remove ── */
  const SHARE_FLAGS = [
    ['gain', 'Gain'],
    ['relative', 'Relative'],
    ['mute', 'Mute'],
    ['solo', 'Solo'],
  ];
  /* the engine reports what a group shares under "shares": copy it onto the group so the view reads g.gain etc. */
  G.norm = function (g) {
    const sh = (g && g.shares) || {};
    SHARE_FLAGS.forEach(([k]) => { if (g && g[k] === undefined && sh[k] !== undefined) g[k] = !!sh[k]; });
    return g;
  };
  let menuPop = null, menuAnchor = null;
  G.closeMenu = function (refocus) {
    if (menuPop) { menuPop.remove(); menuPop = null; }
    if (refocus && menuAnchor && menuAnchor.focus) menuAnchor.focus();
    menuAnchor = null;
  };
  document.addEventListener('pointerdown', (e) => { if (menuPop && !menuPop.contains(e.target)) G.closeMenu(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && menuPop) G.closeMenu(true); });

  /* Making, changing or dissolving a group is no step of the engine's own undo list: what was done before can still be
     undone, so the page's list is kept when the session is read again. */
  const canReread = () => !!(HX.mcp && HX.mcp.connected && (HX.reloadKeepingHistory || HX.loadFromEngine));
  const reread = async () => {
    if (typeof HX.reloadKeepingHistory === 'function') return HX.reloadKeepingHistory();
    if (typeof HX.loadFromEngine === 'function') return HX.loadFromEngine();
    return null;
  };

  /* "Group Drums", but never "Group Group 1" */
  const groupNamed = (name) => (/^group\b/i.test(String(name || '')) ? String(name) : 'Group ' + name);

  function recordGroupUndo(label, undoFn, redoFn) {
    if (typeof HX.commitUndoable === 'function') {
      HX.commitUndoable(label, { undo: undoFn, redo: redoFn, skipDo: true });
    }
  }

  /* A group that is taken apart and made again (Undo, Redo) has new ids each time: idNow finds the one it has now, and its
     channel gets back what it had: volume, pan, sends and effects (js/strip_copy.js). */
  const renewed = new Map();
  const idNow = (id) => { let x = String(id); while (renewed.has(x)) x = renewed.get(x); return x; };
  const partsOf = (g) => ({ groupId: String(g.groupId), busId: g.busId ? String(g.busId) : '', name: g.name, ids: (g.members || []).map((m) => m && m.trackId).filter(Boolean),
    shares: Object.assign({}, ...SHARE_FLAGS.filter(([k]) => g[k] !== undefined).map(([k]) => ({ [k]: !!g[k] }))), strip: null });
  async function takeApart(p) {
    const now = G.list.find((x) => x && String(x.groupId) === idNow(p.groupId));
    if (now) Object.assign(p, partsOf(now), { groupId: p.groupId, busId: p.busId });
    p.strip = HX.stripCopy && p.busId ? await HX.stripCopy.read(idNow(p.busId)).catch(() => null) : null;
    await HX.mcp.call('group_delete', { group_id: idNow(p.groupId), confirm: true });
  }
  async function putBack(p) {
    const r = await HX.mcp.call('group_create', { name: p.name, track_ids: p.ids.map(idNow).filter((id) => HX.track(id)) });   // without the tracks deleted since
    const g = (r && r.group) || {};
    let notes = null;
    if (g.groupId && String(g.groupId) !== idNow(p.groupId)) renewed.set(idNow(p.groupId), String(g.groupId));
    if (g.busId && p.busId) {
      const was = idNow(p.busId);
      if (String(g.busId) !== was) { renewed.set(was, String(g.busId)); if (HX.stripCopy) HX.stripCopy.follow(was, g.busId); }
      if (p.strip) notes = await HX.stripCopy.put(HX.mcp, g.busId, p.strip);
    }
    if (Object.keys(p.shares).length) await HX.mcp.call('group_set', Object.assign({ group_id: idNow(p.groupId) }, p.shares)).catch(() => {});
    const more = notes && HX.stripCopy.words(notes);
    if (more) HX.toast(p.name + ' is back. ' + more, 7000);
  }
  /* one step of the undo list for a group that was made (made: true) or taken apart */
  function recordGroup(label, p, made) {
    const then = (fn) => async () => { await fn(p); sig = ''; await reread().catch(() => {}); await G.read(); };
    recordGroupUndo(label, then(made ? takeApart : putBack), then(made ? putBack : takeApart));
  }

  G.setFlag = async function (g, flag, val, _fromUndo) {
    if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
    const was = !!g[flag];
    const next = !!val;
    g[flag] = next;
    const args = { group_id: idNow(g.groupId) };
    args[flag] = next;
    try {
      const r = await HX.mcp.call('group_set', args);
      const rg = r && r.group && G.norm(r.group);
      if (rg && rg[flag] !== undefined) g[flag] = !!rg[flag];
    } catch (e) {
      g[flag] = was;
      HX.toast('Group ' + flag + ': ' + errMsg(e), 3600);
      return false;
    }
    sig = '';
    HX.emit('session-light');
    if (!_fromUndo && was !== next) {
      recordGroupUndo(
        g.name + ' share ' + flag + (next ? ' on' : ' off'),
        () => G.setFlag(g, flag, was, true),
        () => G.setFlag(g, flag, next, true)
      );
    }
    return true;
  };

  G.addMember = async function (g, trackId, _fromUndo) {
    if (!trackId) return false;
    if (HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    /* Guard against cycles when nesting a group bus inside another group */
    const targetSub = G.byBus.get(trackId);
    if (targetSub && G.isAncestor(targetSub, g.busId)) {
      HX.toast('Cannot nest a group inside one of its own child groups', 3600);
      return false;
    }
    try {
      await HX.mcp.call('group_add', { group_id: idNow(g.groupId), track_ids: [idNow(trackId)] });
    } catch (e) {
      HX.toast('Could not add track: ' + errMsg(e), 4200);
      return false;
    }
    const tr = HX.track(trackId);
    HX.toast('Added ' + (tr ? tr.name : trackId) + ' to ' + g.name);
    sig = '';
    if (canReread()) {
      try { await reread(); await G.read(); } catch (e) { await G.read(); }
    } else {
      g.members = (g.members || []).concat({ trackId });
      apply(G.list);
      HX.emit('session-light');
    }
    if (!_fromUndo) {
      recordGroupUndo(
        'Add ' + (tr ? tr.name : trackId) + ' to ' + g.name,
        async () => {
          await HX.mcp.call('group_remove', { group_id: idNow(g.groupId), track_ids: [idNow(trackId)], confirm: true });
          sig = '';
          if (canReread()) await reread().catch(() => {});
          await G.read();
        },
        () => G.addMember(g, trackId, true)
      );
    }
    return true;
  };

  G.removeMember = async function (g, trackId, _fromUndo) {
    if (!trackId) return false;
    if (HX.editBlocked()) { HX.toast(HX.editBlocked(), 3600); return false; }
    const tr = HX.track(trackId);
    const label = tr ? tr.name : trackId;
    const last = (g.members || []).length <= 1;
    const parts = partsOf(g);
    if (!_fromUndo) {
      const yes = await HX.confirm('Remove “' + label + '” from “' + g.name + '”?',
        label + ' leaves the group and routes back to the master' + (last ? '; it is the last track, so the group and its bus (with its effects and sends) are removed too. Undo brings the group back.' : '. Undo puts it into the group again.'), 'Remove');
      if (!yes) return false;
    }
    try {
      if (last && !_fromUndo) await takeApart(parts);
      else await HX.mcp.call('group_remove', { group_id: idNow(g.groupId), track_ids: [idNow(trackId)], confirm: true });
    } catch (e) {
      HX.toast('Could not remove track: ' + errMsg(e), 4200);
      return false;
    }
    HX.toast('Removed ' + label + ' from ' + g.name);
    sig = '';
    if (canReread()) {
      try { await reread(); await G.read(); } catch (e) { await G.read(); }
    } else {
      g.members = (g.members || []).filter((m) => m.trackId !== trackId);
      apply(G.list);
      HX.emit('session-light');
    }
    if (!_fromUndo && last) recordGroup('Remove ' + label + ' from ' + g.name, parts, false);
    if (!_fromUndo && !last) {
      recordGroupUndo(
        'Remove ' + label + ' from ' + g.name,
        () => G.addMember(g, trackId, true),
        () => G.removeMember(g, trackId, true)
      );
    }
    return true;
  };

  G.openMenu = function (g, anchor) {
    G.closeMenu();
    const r = anchor && anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: 16, bottom: 16 };
    const pop = h('div.grp-pop', {
      role: 'dialog', 'aria-label': groupNamed(g.name) + ' options',
      style: { left: Math.max(8, Math.min(r.left, (window.innerWidth || 800) - 224)) + 'px', top: (r.bottom + 4) + 'px' },
    });
    pop.append(h('div.grp-pop-hd', null, g.name + ' · Share'));
    const flags = h('div.grp-pop-flags');
    SHARE_FLAGS.forEach(([key, label]) => {
      const cb = h('input', {
        type: 'checkbox', 'data-flag': key, 'aria-label': 'Share ' + label.toLowerCase(),
        onchange: async () => { const ok = await G.setFlag(g, key, cb.checked); if (!ok) cb.checked = !!g[key]; },
      });
      cb.checked = !!g[key];
      flags.append(h('label.grp-pop-chk', null, cb, ' ', label));
    });
    pop.append(flags);

    pop.append(h('div.grp-pop-hd', null, 'Tracks'));
    const memList = h('div.grp-pop-mems');
    const members = g.members || [];
    if (!members.length) memList.append(h('small.grp-pop-empty', null, 'No tracks in group'));
    members.forEach((m) => {
      const tr = HX.track(m.trackId);
      const name = tr ? tr.name : m.trackId;
      memList.append(h('div.grp-pop-mem', null,
        h('span', null, name),
        h('button.grp-pop-rm', {
          'aria-label': 'Remove ' + name + ' from ' + g.name,
          onclick: async () => { G.closeMenu(); await G.removeMember(g, m.trackId); },
        }, '×')));
    });
    pop.append(memList);

    /* Allow adding ungrouped audio tracks, MIDI tracks, or other non-ancestor group buses (nested groups) */
    const cand = (S.session && S.session.tracks || []).filter((t) => {
      if (!t || t.isMaster || G.ofMember(t)) return false;
      if (t.id === g.busId) return false;
      const sub = G.ofBus(t);
      if (sub && G.isAncestor(sub, g.busId)) return false;
      return true;
    });
    if (cand.length) {
      const sel = h('select.grp-pop-sel', { 'aria-label': 'Add track to ' + g.name });
      cand.forEach((t) => sel.append(h('option', { value: t.id }, (t.isGroup ? 'Group: ' : '') + t.name)));
      const addBtn = h('button.grp-pop-add', {
        onclick: async () => { const id = sel.value; G.closeMenu(); await G.addMember(g, id); },
      }, 'Add');
      pop.append(h('div.grp-pop-addrow', null, sel, addBtn));
    }
    pop.append(h('button.grp-pop-un', { onclick: () => { G.closeMenu(); G.ungroup(g); } }, 'Ungroup…'));
    pop.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Escape') G.closeMenu(true); });
    menuPop = pop; menuAnchor = anchor || null;
    document.body.append(pop);
    /* near the bottom of the window the options open upwards, so "Ungroup…" is never off screen */
    const pr = pop.getBoundingClientRect();
    const vh = window.innerHeight || 600;
    if (pr.height && pr.bottom > vh - 8) pop.style.top = Math.max(8, vh - 8 - pr.height) + 'px';
    const first = pop.querySelector('input');
    if (first && first.focus) first.focus();
    return pop;
  };

  /* ── the header of a group bus, and its members' indent (arrange.js calls this for every header) ── */
  G.decorateHeader = function (t, el, nameEl) {
    const g = G.ofBus(t);
    if (g) {
      el.classList.add('th-group');
      const arm = el.querySelector('.tog.r'); if (arm) arm.remove();   // a bus is not recorded onto
      const n = (g.members || []).length;
      const tog = h('button.grp-fold', {
        'aria-label': (g.folded ? 'Unfold ' : 'Fold ') + g.name,
        'aria-expanded': String(!g.folded),
        'data-info': (g.folded ? 'Unfold ' : 'Fold ') + g.name + ' (' + n + ' track' + (n === 1 ? '' : 's') + ') · Right-click for group options / delete group',
        onpointerdown: (e) => e.stopPropagation(),
        onclick: (e) => { e.stopPropagation(); G.fold(g, !g.folded); },
        oncontextmenu: (e) => { e.preventDefault(); e.stopPropagation(); G.openMenu(g, tog); },
      }, g.folded ? '▸' : '▾');
      const nameRow = nameEl.querySelector('.th-name-row');
      if (nameRow) {
        const arrFold = nameRow.querySelector('.arr-fold-btn');
        if (arrFold) arrFold.replaceWith(tog);
        else nameRow.prepend(tog);
        /* a header decorated again keeps one listener, which opens the group (and its fold button) as they are now */
        nameRow._hxGrpTog = tog;
        if (!nameRow._hxGroupMenu) {
          nameRow._hxGroupMenu = true;
          nameRow.addEventListener('contextmenu', (e) => {
            const cur = G.byBus.get(t.id);
            if (!cur) return;
            e.preventDefault(); e.stopPropagation();
            G.openMenu(cur, nameRow._hxGrpTog || nameRow);
          });
        }
      } else {
        (nameEl.querySelector('b') || nameEl).prepend(tog);
      }
      const small = nameEl.querySelector('small');
      if (small) small.textContent = 'Group · ' + n + ' track' + (n === 1 ? '' : 's');
      const depth = G.depth(t);
      if (depth > 0) { el.classList.add('th-member'); el.dataset.groupDepth = String(depth); }
      return;
    }
    if (G.ofMember(t)) {
      el.classList.add('th-member');
      el.dataset.groupDepth = String(G.depth(t));
    }
  };
  /* a mixer strip: the bus gets a "group" tag, members a thin line in the group's colour */
  G.decorateStrip = function (t, el) {
    const g = G.ofBus(t);
    if (g) {
      el.classList.add('strip-group'); el.dataset.groupName = g.name;
      const depth = G.depth(t);
      if (depth > 0) { el.classList.add('strip-member'); el.dataset.groupDepth = String(depth); }
      const arm = el.querySelector('.tog.r'); if (arm) arm.remove();   // a bus is not recorded onto
      const n = el.querySelector('.s-name');
      if (n) {
        n.dataset.info = groupNamed(g.name) + ' · Right-click group button for options & Delete / Ungroup';
        if (!n._hxGroupMenu) {   /* a strip that is decorated again keeps one listener, and opens the group as it is now */
          n._hxGroupMenu = true;
          n.addEventListener('contextmenu', (e) => {
            const cur = G.byBus.get(t.id);
            if (!cur) return;
            e.preventDefault();
            e.stopPropagation();
            G.openMenu(cur, n.querySelector('.mx-grp-fold') || n);
          });
        }
      }
      return;
    }
    if (G.ofMember(t)) {
      el.classList.add('strip-member');
      el.dataset.groupDepth = String(G.depth(t));
    }
  };

  /* ── make a group ── */
  function addTool() {
    const tools = HX.$('.arr-tools'); if (!tools || HX.$('#groupBtn')) return;
    const b = h('button.btn.ghost#groupBtn', { title: 'Group tracks (⌘G): a group track with its own bus and fader, as in Live', 'data-info': 'Group tracks (⌘G): a group track with its own bus and fader, as in Live', onclick: () => G.create() }, 'Group…');
    const imp = HX.$('#importBtn');
    tools.insertBefore(b, imp && imp.parentNode === tools ? imp : null);
  }
  HX.on('live', () => { const b = HX.$('#groupBtn'); if (b) b.disabled = !G.available(); });

  function plainGroupErr(e) {
    const msg = String((e && e.message) || e || '');
    if (/json-rpc|-\d{5}|invalid params|\{.*\}/i.test(msg)) return 'Could not group those tracks — one or more tracks cannot be grouped.';
    return msg || 'Could not group those tracks.';
  }

  G.create = async function (preselect) {
    if (!G.available()) return HX.toast('Groups need the engine (Start, top right)');
    if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
    if (!S.session || !Array.isArray(S.session.tracks)) return HX.toast('Open a session to group tracks');
    /* Allow Audio tracks, MIDI tracks, AND existing top-level group buses (for Nested Groups) */
    const cand = S.session.tracks.filter((t) => t && t.real && !t.isMaster && !G.ofMember(t));
    if (cand.length < 1) return HX.toast('Every track is already in a group');
    const sel = new Set(preselect || HX.selectedTrackIds());   /* every selected track is ticked (shift-click, ⌘-click) */
    const name = h('input.grp-name', { type: 'text', value: 'Group', 'aria-label': 'Group name' });
    const list = h('div.grp-list');
    cand.forEach((t) => {
      const cb = h('input', { type: 'checkbox', value: t.id });
      cb.checked = sel.has(t.id);
      const tag = t.isGroup ? ' [Group]' : (t.kind === 'midi' ? ' [MIDI]' : '');
      list.append(h('label', null, cb, ' ', t.name + tag));
    });
    const body = h('div.grp-form', null, h('label', null, 'Name ', name), list,
      h('small', null, 'The ticked tracks play through one new group channel: its fader and effects work on all of them. Undo takes the group apart again.'));
    const yes = await HX.confirm('Group tracks', body, 'Group', { safe: true });
    if (!yes) return;
    const ids = [...list.querySelectorAll('input:checked')].map((x) => x.value);
    if (!ids.length) return HX.toast('Tick at least one track');
    const gName = name.value.trim() || 'Group';
    let r, groupedIds = ids, skipped = [];
    /* group_create / group_add / group_delete already wait 40 s (SLOW_MS in mcp.js); the check after a failure waits
       15 s for group_list, since the engine can still be busy making the group that "timed out" */
    try { r = await HX.mcp.call('group_create', { name: gName, track_ids: ids }); }
    catch (e) {
      let existing = null, sameName = false;
      try {
        const gl = await HX.mcp.call('group_list', {}, { quiet: true, timeoutMs: 15000 });
        const want = new Set(ids);
        for (const g of (gl && gl.groups) || []) {
          if (!g || g.name !== gName) continue;
          const mIds = (g.members || []).map((m) => (typeof m === 'string' ? m : m.trackId)).filter(Boolean);
          if (mIds.length === want.size && mIds.every((id) => want.has(id))) { existing = g; break; }
          sameName = true;
        }
      } catch (_) {}
      if (existing) {
        r = { group: existing };
      } else if (sameName) {
        return HX.toast('A group named “' + gName + '” already exists with other tracks — choose another name.', 4800);
      } else {
        if (ids.length === 1) return HX.toast(plainGroupErr(e), 4200);
        /* one refused track must not fail the others: retry with the tracks the engine accepts */
        const ok = [];
        for (const id of ids) {
          try {
            if (!r) { r = await HX.mcp.call('group_create', { name: gName, track_ids: [id] }); ok.push(id); }
            else if (r.group && r.group.groupId) { await HX.mcp.call('group_add', { group_id: r.group.groupId, track_ids: [id] }); ok.push(id); }
            else skipped.push(id);
          } catch (_) { skipped.push(id); }
        }
        if (!ok.length) return HX.toast(plainGroupErr(e), 4200);
        groupedIds = ok;
      }
    }
    const made = (r && r.group && r.group.name) || gName;
    let liveGroupId = (r && r.group && r.group.groupId) || null;
    HX.log('mcp', 'group_create ' + made + ' · ' + groupedIds.length + ' track(s)');
    const skipNote = skipped.length ? ' (' + skipped.length + ' track' + (skipped.length > 1 ? 's' : '') + ' could not be grouped)' : '';
    HX.toast('Grouped ' + groupedIds.length + ' track' + (groupedIds.length > 1 ? 's' : '') + ' as ' + made + skipNote);
    /* the group is made: a failed read of the session is said as that, not as "Not grouped" */
    try {
      await reread();
      sig = '';
      await G.read();                                  // the new group's header shows now, not on the next 3 s read
      if (!liveGroupId) {
        const found = G.list.find((x) => x && x.name === made);
        if (found) liveGroupId = found.groupId;
      }
    }
    catch (e) { HX.toast('Grouped as ' + made + ', but the view could not read the session again: ' + errMsg(e) + ' (it tries again in a few seconds)', 5200); }
    if (liveGroupId) {
      const g = G.list.find((x) => x && String(x.groupId) === String(liveGroupId)) || (r && r.group) || {};
      recordGroup('Group ' + groupedIds.length + ' track' + (groupedIds.length > 1 ? 's' : '') + (/^group$/i.test(made) ? '' : ' as ' + made), Object.assign(partsOf(g), { groupId: String(liveGroupId), name: made, ids: groupedIds }), true);
    }
  };

  G.ungroup = async function (g) {
    if (HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
    const bus = HX.track(g.busId);
    const work = (bus && bus.devices && bus.devices.length) || 0;
    const parts = partsOf(g), n = parts.ids.length;
    const yes = await HX.confirm('Ungroup “' + g.name + '”?', (n === 1 ? 'Its track goes' : 'Its ' + n + ' tracks go') + ' to the master again and the group’s channel is removed'
      + (work ? ', with its ' + (work === 1 ? 'effect' : work + ' effects') : '') + '. Undo brings the group back, with its volume, pan, sends and effects.', 'Ungroup');
    if (!yes) return;
    try { await takeApart(parts); }
    catch (e) { return HX.toast('Not ungrouped: ' + errMsg(e), 4200); }
    HX.toast('Ungrouped ' + g.name);
    apply(G.list.filter((x) => x !== g)); sig = '';   // the tracks are free at once: Group… does not wait for the next read
    try { await reread(); }
    catch (e) { HX.toast('Ungrouped ' + g.name + ', but the view could not read the session again: ' + errMsg(e) + ' (it tries again in a few seconds)', 5200); }
    if (n) recordGroup('Ungroup ' + (/^group$/i.test(g.name) ? 'tracks' : g.name), parts, false);
  };

  document.addEventListener('keydown', (e) => {
    if (HX.modalOpen() || (HX.noEngineScreen && HX.noEngineScreen()) || e.repeat) return;   // dead behind a dialog and on the no-engine screen
    if (e.target && e.target.closest && e.target.closest('input,textarea,select,[contenteditable]')) return;
    const mod = e.metaKey || e.ctrlKey;
    const key = String(e.key || '').toLowerCase();   /* some keydown events (autofill, dead keys) carry no key */
    if (mod && e.shiftKey && !e.altKey && key === 'g') {
      e.preventDefault();
      if (!G.available()) return HX.toast('Groups need the engine (Start, top right)');
      const selT = HX.track && S.ui && HX.track(S.ui.trackId);
      const g = selT && ((G.ofBus && G.ofBus(selT)) || (G.ofMember && G.ofMember(selT)));
      if (!g) return HX.toast('Select a group bus or member track to ungroup');
      G.ungroup(g);
      return;
    }
    const matchGroup = HX.matchAction ? HX.matchAction(e, 'group') : (mod && !e.shiftKey && !e.altKey && key === 'g');
    if (matchGroup) {
      e.preventDefault();
      if (!G.available()) return HX.toast('Groups need the engine (Start, top right)');
      G.create();
    }
  });
})();
