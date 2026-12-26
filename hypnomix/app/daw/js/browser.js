/* Hypnomix · Browser: categories and places on top, items below, a real audio preview strip at the bottom.
   Double-clicking an audio effect adds it to the selected track.
   Every sound is one kind of row, whether HypnoMix makes it (Sounds, Drums, Clips, Samples) or it is a file (This
   Project, User Library, a folder added to Places, Other Apps): the app lists them all (hypnomix/app/daw_sounds.py,
   POST /api/daw/sounds/…, the page's token on every call) and a row carries only the id the app gave it.
     click            selects
     ▶ or Space       plays a short preview (at most 8 s, turned down: about -9 dBFS); ■, Esc or transport Play stops it
     double-click     puts it on a new track at the playhead
     Enter            puts it on the selected audio track at the playhead (a new track when none is selected)
     drag             onto a track, or below the tracks for a new one
   A file's path never comes from the page: the app works it out from the id, and only for an id it listed.
   The "Plug-ins" section lists scanned plug-ins (plugin_list_available + plugin_scan_status + plugin_blocklist),
   grouped by format and category, with search, Rescan (plugin_rescan) and insert on double-click, Enter or drag onto
   a track (live.js addPlugin); it is hidden when the engine has no plugin_list_available. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const plugName = (n) => (HX.plugName ? HX.plugName(n) : String(n));   // our plug-ins read "HypnoMix …" (util.js)
  let root, list, cats, query = '', cat = 'afx', selItem = null;
  let previewing = null, prevBtn = null, prevName = null, prevMeta = null;
  let scannedPlugins = [], scanStatus = { scanning: false, scanned: 0, total: 0, current: '' }, scanTimer = null, rescanBusy = false;

  const ICON = {
    sounds: 'M2 9c2-6 4 6 6 0s4 6 6 0', drums: 'M3 6h10v5H3zM3 6l2-3h6l2 3', inst: 'M2 4h12v8H2zM5 4v5M8 4v5M11 4v5', afx: 'M3 12V4M8 12V4M13 12V4M1.5 9h3M6.5 6h3M11.5 10h3',
    mfx: 'M4 12V5l8-2v7M4 12a1.5 1.5 0 1 1-1.5-1.5M12 10a1.5 1.5 0 1 1-1.5-1.5', plug: 'M5 2v4M11 2v4M3 6h10v3a5 5 0 0 1-10 0zM8 14v-1', grooves: 'M2 11c2-6 4 0 6-6s4 6 6 0', clips: 'M2 4h12v8H2zM2 7h12',
    samples: 'M2 8h1l1-3 2 7 2-9 2 8 1-3h3', hx: 'M8 2a6 6 0 1 0 0 12A6 6 0 1 0 8 2zm0 3a3 3 0 1 0 0 6 3 3 0 1 0 0-6z', proj: 'M2 4h5l1 1.5h6V13H2z', snaps: 'M3 3h10v10H3zM6 3v10', user: 'M8 8a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM3 14c0-3 2.5-4.5 5-4.5s5 1.5 5 4.5',
    folder: 'M2 4h5l1 1.5h6V13H2z', other: 'M2 5h12v8H2zM5 5V3h6v2M2 9h12',
  };
  const svg = (k) => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('width', '16'); s.setAttribute('height', '16'); s.setAttribute('viewBox', '0 0 16 16'); const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', ICON[k] || ICON.folder); p.setAttribute('fill', 'none'); p.setAttribute('stroke', 'currentColor'); p.setAttribute('stroke-width', '1.3'); p.setAttribute('stroke-linejoin', 'round'); s.appendChild(p); return s; };
  const EMPTY_ICON = {
    search: ['M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z', 'M20 20l-4.2-4.2'],
    folder: ['M3 6a2 2 0 0 1 2-2h4.2l1.8 2H19a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z'],
    plug: ['M9 3v5', 'M15 3v5', 'M6 8h12v3a6 6 0 0 1-12 0V8z', 'M12 17v4'],
  };
  function emptySvg(kind) {
    if (typeof document === 'undefined' || !document.createElementNS) return h('span');
    const ns = 'http://www.w3.org/2000/svg';
    const s = document.createElementNS(ns, 'svg');
    s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('width', '32');
    s.setAttribute('height', '32');
    s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', '1.6');
    s.setAttribute('stroke-linecap', 'round');
    s.setAttribute('stroke-linejoin', 'round');
    s.setAttribute('aria-hidden', 'true');
    (EMPTY_ICON[kind] || EMPTY_ICON.folder).forEach((d) => {
      const p = document.createElementNS(ns, 'path');
      p.setAttribute('d', d);
      s.appendChild(p);
    });
    return s;
  }
  const openStore = () => (HX.openAppOverlay ? HX.openAppOverlay('store') : HX.leavePage('/#store'));
  const clearSearch = () => {
    if (HX.browserSearch) HX.browserSearch.value = '';
    query = '';
    if (popTitle) popTitle.textContent = popTitleFor(cat);
    renderItems();
  };
  function emptyCard(kind, title, sub, acts) {
    const subEl = sub ? (Array.isArray(sub) ? h('p.hx-empty-sub', null, ...sub) : h('p.hx-empty-sub', null, sub)) : null;
    const actList = (acts || []).filter(Boolean);
    return h('div.hx-empty', null,
      h('div.hx-empty-ico', null, emptySvg(kind)),
      h('b.hx-empty-title', null, title),
      subEl,
      actList.length ? h('div.hx-empty-acts', null, ...actList) : null);
  }

  function fmtDur(sec) {
    if (sec == null || !isFinite(sec)) return '';
    const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
    return m + ':' + (s < 10 ? '0' : '') + s;
  }
  function fmtMeta(it) {
    const parts = [];
    if (it.sub) parts.push(it.sub);
    if (it.seconds != null) parts.push(fmtDur(it.seconds));
    if (it.rate) parts.push((it.rate % 1000 === 0 ? (it.rate / 1000) : (it.rate / 1000).toFixed(1)) + 'k');
    return parts.join(' · ');
  }
  const asItem = (n) => (typeof n === 'string' ? { name: n } : n);
  const isSound = (it) => !!(it && it.id && !it.off);       /* a row that can be heard and put on a track */
  const selected = () => (selItem && SN.byId.get(selItem)) || null;

  /* ── the app's one list (the app: /api/daw/sounds/…) ── */
  const SOUND_CATS = ['sounds', 'drums', 'clips', 'samples'];
  const DRAG_TYPE = 'application/x-hypnomix-audio';
  const PREVIEW_GAIN = 0.7;      // on top of the app's own cap (a preview never peaks above -6 dBFS): about -9 dBFS at most
  const ROWS_MAX = 400;          // initial page size (lifted cleanly via paged "Show more" windowing)
  const SN = (HX.sounds = { data: null, error: '', at: 0, busy: null, byId: new Map() });
  const placeKey = (k) => k === 'proj' || k === 'user' || k === 'other' || k.startsWith('place:') || k.startsWith('xprj:');
  let extProjects = [], extProjectsDir = '~/Music/HypnoMix/External Projects', extLoading = false;

  /* ── Live 12 Parity State: Tokenized Search, Paging, Tags, 7 Color Collections, History, Hot-Swap, Similarity, Project Tracks, Presets ── */
  const COLLECTIONS = [
    { id: '1', name: 'Red',    color: '#ff4d5a' },
    { id: '2', name: 'Orange', color: '#ff9e1b' },
    { id: '3', name: 'Yellow', color: '#f5d020' },
    { id: '4', name: 'Green',  color: '#34d399' },
    { id: '5', name: 'Blue',   color: '#38bdf8' },
    { id: '6', name: 'Purple', color: '#a78bfa' },
    { id: '7', name: 'Gray',   color: '#9ca3af' },
  ];
  const TAGS_STORAGE_KEY = 'hx.browser.tags.v1';
  const PRESETS_STORAGE_KEY = 'hx.browser.presets.v1';
  let tagState = {
    tags: {},
    collections: { '1': [], '2': [], '3': [], '4': [], '5': [], '6': [], '7': [] },
    custom_tags: ['Punchy', 'Warm', 'Dark', 'Bright', 'Analog', 'Drums', 'Bass', 'Synth', 'Vocal', 'FX'],
  };
  try {
    const savedT = JSON.parse(localStorage.getItem(TAGS_STORAGE_KEY) || 'null');
    if (savedT && typeof savedT === 'object') {
      if (savedT.tags) tagState.tags = savedT.tags;
      if (savedT.collections) Object.assign(tagState.collections, savedT.collections);
      if (Array.isArray(savedT.custom_tags)) tagState.custom_tags = savedT.custom_tags;
    }
  } catch (_) {}
  let userPresets = [];
  try {
    const savedP = JSON.parse(localStorage.getItem(PRESETS_STORAGE_KEY) || '[]');
    if (Array.isArray(savedP)) userPresets = savedP;
  } catch (_) {}
  const activeFilterTags = new Set();
  let rowLimit = ROWS_MAX;
  let previewWarped = true;
  let previewStopOnPlay = false;   // Tempo-synced preview stays audible when Transport plays
  let warpToggleBtn = null;
  let hotSwapState = { active: false, target: null, original: null };
  let similarState = null;         // { targetName, targetId, items: [...] }
  const expandedProjects = new Map(); // path -> { open, loading, tracks, error }
  const navHistory = [];
  let navIdx = -1;
  let navSuppress = false;
  let navBackBtn = null, navFwdBtn = null, tagBarEl = null, hotSwapBarEl = null;

  /* Multi-word tokenized AND search: "kick 808" matches iff BOTH "kick" AND "808" appear */
  function queryTokens(q) {
    return String(q || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
  }
  function matchesTokens(haystack, q) {
    const toks = Array.isArray(q) ? q : queryTokens(q);
    if (!toks.length) return true;
    const hLow = String(haystack || '').toLowerCase();
    for (let i = 0; i < toks.length; i++) {
      if (!hLow.includes(toks[i])) return false;
    }
    return true;
  }
  HX.browserMatchesQuery = matchesTokens;

  function persistTagStateLocal() {
    try { localStorage.setItem(TAGS_STORAGE_KEY, JSON.stringify(tagState)); } catch (_) {}
  }
  function loadTagsFromServer() {
    if (!HX.api || !HX.api.inApp || typeof HX.api.post !== 'function') return Promise.resolve(tagState);
    return HX.api.post('/api/daw/sounds/tags', { action: 'get' }).then((r) => {
      if (r && typeof r === 'object') {
        if (r.tags) tagState.tags = r.tags;
        if (r.collections) Object.assign(tagState.collections, r.collections);
        if (Array.isArray(r.custom_tags)) tagState.custom_tags = r.custom_tags;
        persistTagStateLocal();
        if (root) { renderCats(); renderTagBar(); renderItems(); }
      }
      return tagState;
    }, () => tagState);
  }
  function itemKeyOf(it) {
    if (!it) return '';
    if (typeof it === 'string') return it;
    return String(it.id || it.pluginId || it.name || '');
  }
  const BT = (HX.browserTags = {
    COLLECTIONS,
    getState: () => tagState,
    allTags: () => tagState.custom_tags.slice(),
    getTags(key) { return (tagState.tags[String(key || '')] || []).slice(); },
    getCollections(key) {
      const k = String(key || '');
      return COLLECTIONS.filter((c) => (tagState.collections[c.id] || []).includes(k));
    },
    toggleTag(key, tag) {
      const k = String(key || '').trim(), t = String(tag || '').trim();
      if (!k || !t) return false;
      const cur = tagState.tags[k] ? tagState.tags[k].slice() : [];
      const idx = cur.indexOf(t);
      if (idx >= 0) cur.splice(idx, 1);
      else {
        cur.push(t);
        if (!tagState.custom_tags.includes(t)) tagState.custom_tags.push(t);
      }
      if (cur.length) tagState.tags[k] = cur;
      else delete tagState.tags[k];
      persistTagStateLocal();
      if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
        HX.api.post('/api/daw/sounds/tags', { action: 'toggle_tag', key: k, tag: t }).catch(() => {});
      }
      if (root) { renderTagBar(); renderItems(); }
      return idx < 0;
    },
    toggleCollection(key, colId) {
      const k = String(key || '').trim(), cid = String(colId || '').trim();
      if (!k || !tagState.collections[cid]) return false;
      const arr = tagState.collections[cid];
      const idx = arr.indexOf(k);
      if (idx >= 0) arr.splice(idx, 1);
      else arr.push(k);
      persistTagStateLocal();
      if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
        HX.api.post('/api/daw/sounds/tags', { action: 'toggle_collection', key: k, collection: cid }).catch(() => {});
      }
      const def = COLLECTIONS.find((c) => c.id === cid);
      if (HX.toast && def) HX.toast((idx < 0 ? 'Added to ' : 'Removed from ') + def.name + ' Collection');
      if (root) { renderCats(); renderItems(); }
      return idx < 0;
    },
    toggleFilterTag(tag) {
      if (activeFilterTags.has(tag)) activeFilterTags.delete(tag);
      else activeFilterTags.add(tag);
      rowLimit = ROWS_MAX;
      if (root) { renderTagBar(); renderItems(); }
      return activeFilterTags.has(tag);
    },
    clearFilterTags() {
      activeFilterTags.clear();
      rowLimit = ROWS_MAX;
      if (root) { renderTagBar(); renderItems(); }
    },
    activeFilterTags: () => Array.from(activeFilterTags),
  });

  function syncNavButtons() {
    if (navBackBtn) navBackBtn.disabled = navIdx <= 0;
    if (navFwdBtn) navFwdBtn.disabled = navIdx < 0 || navIdx >= navHistory.length - 1;
  }
  function pushNavState(nextCat, nextQuery) {
    if (navSuppress) return;
    const snap = { cat: nextCat != null ? nextCat : cat, query: nextQuery != null ? nextQuery : query };
    const cur = navHistory[navIdx];
    if (cur && cur.cat === snap.cat && cur.query === snap.query) return;
    if (navIdx < navHistory.length - 1) navHistory.splice(navIdx + 1);
    navHistory.push(snap);
    if (navHistory.length > 50) navHistory.shift();
    navIdx = navHistory.length - 1;
    syncNavButtons();
  }
  function restoreNavAt(idx) {
    if (idx < 0 || idx >= navHistory.length) return false;
    navIdx = idx;
    const st = navHistory[idx];
    navSuppress = true;
    cat = st.cat;
    query = st.query;
    similarState = null;
    rowLimit = ROWS_MAX;
    if (HX.browserSearch) HX.browserSearch.value = query;
    renderCats();
    renderTagBar();
    renderItems();
    openPopout();
    navSuppress = false;
    syncNavButtons();
    return true;
  }
  HX.browserHistory = {
    back: () => restoreNavAt(navIdx - 1),
    forward: () => restoreNavAt(navIdx + 1),
    state: () => ({ index: navIdx, length: navHistory.length }),
  };

  /* ── Hot-Swap Mode (Q): audition replacement samples/presets/devices in-place while transport plays ── */
  function syncHotSwapUI() {
    const btn = HX.$('#btnHotSwap');
    if (btn) {
      btn.classList.toggle('on', hotSwapState.active);
      btn.setAttribute('aria-pressed', String(hotSwapState.active));
    }
    if (hotSwapBarEl) {
      hotSwapBarEl.hidden = !hotSwapState.active;
      const lbl = hotSwapBarEl.querySelector && hotSwapBarEl.querySelector('.br-hs-label');
      if (lbl) lbl.textContent = 'Hot-Swap Active' + (hotSwapState.target ? ' · ' + hotSwapState.target : ' · Selected Track / Clip');
    }
  }
  async function applyHotSwapItem(k, it) {
    if (!it) return false;
    const t = HX.track && HX.track(S.ui.trackId);
    if (isSound(it)) {
      playPreview(it);
      const selClip = S.ui.clipId && HX.findClip && HX.findClip(S.ui.clipId);
      if (selClip && selClip.clip) {
        selClip.clip.name = it.name;
        selClip.clip.hotSwapId = it.id;
        if (HX.arrange) HX.arrange.dirty = true;
      }
      if (HX.emit) HX.emit('hot-swap-apply', { kind: 'sample', item: it, trackId: t && t.id });
      HX.toast && HX.toast('Hot-Swap audition: ' + it.name + (t ? ' on ' + t.name : ''));
      return true;
    }
    if (it.plugin) {
      await insertPlugin(t, it.plugin);
      HX.toast && HX.toast('Hot-Swapped plug-in: ' + it.plugin.name);
      return true;
    }
    if (t && (k === 'afx' || k === 'mfx' || k === 'inst' || k === 'hx')) {
      activate(k, it);
      return true;
    }
    return false;
  }
  HX.hotSwap = {
    isActive: () => hotSwapState.active,
    enter(targetLabel) {
      const t = HX.track && HX.track(S.ui.trackId);
      hotSwapState.active = true;
      hotSwapState.target = targetLabel || (t ? t.name : 'Selected Track');
      openPopout();
      syncHotSwapUI();
      HX.toast && HX.toast('Hot-Swap ON (Q) — click any sound/device to audition in-place · Esc to exit');
      return true;
    },
    exit() {
      if (!hotSwapState.active) return false;
      hotSwapState.active = false;
      hotSwapState.target = null;
      syncHotSwapUI();
      HX.toast && HX.toast('Hot-Swap OFF');
      return false;
    },
    toggle(targetLabel) {
      return hotSwapState.active ? HX.hotSwap.exit() : HX.hotSwap.enter(targetLabel);
    },
    applyItem: applyHotSwapItem,
  };

  /* ── Sound Similarity Search UI ── */
  HX.findSimilarSounds = async function (itemOrPath) {
    const it = (itemOrPath && typeof itemOrPath === 'object') ? itemOrPath : null;
    const targetId = it ? (it.id || '') : (typeof itemOrPath === 'string' && !itemOrPath.includes('/') ? itemOrPath : '');
    const targetPath = (!targetId && typeof itemOrPath === 'string') ? itemOrPath : (it && it.path) || '';
    const targetName = (it && it.name) || (targetPath ? targetPath.split(/[\\/]/).pop() : targetId) || 'Sound';
    if (HX.api && HX.api.inApp && typeof HX.api.post === 'function' && (targetId || targetPath)) {
      try {
        const res = await HX.api.post('/api/daw/sounds/similar', { id: targetId || undefined, path: targetPath || undefined, limit: 18 });
        if (res && Array.isArray(res.items)) {
          similarState = { targetId, targetName: (res.target && res.target.name) || targetName, items: res.items };
          openPopout();
          renderItems();
          HX.toast && HX.toast('Found ' + res.items.length + ' sounds similar to ' + similarState.targetName);
          return similarState;
        }
      } catch (e) {
        HX.toast && HX.toast('Similarity search: ' + e.message, 3200);
      }
    }
    /* Offline/Demo fallback: score library items by shared timbre/category tokens */
    const toks = queryTokens(targetName.replace(/[_.-]+/g, ' '));
    const pool = [];
    const seen = new Set([targetId]);
    Object.keys(HX.BROWSER.items || {}).forEach((k) => {
      (HX.BROWSER.items[k] || []).forEach((raw) => {
        const cand = asItem(raw);
        const key = itemKeyOf(cand);
        if (!key || seen.has(key) || cand.off) return;
        seen.add(key);
        const hay = ((cand.name || '') + ' ' + (cand.sub || '') + ' ' + (cand.group || '') + ' ' + (cand.cat || '')).toLowerCase();
        let score = 0.35;
        toks.forEach((tk) => { if (hay.includes(tk)) score += 0.22; });
        if (it && cand.kind && it.kind === cand.kind) score += 0.15;
        pool.push(Object.assign({}, cand, { _cat: k, similarity: Math.min(0.99, score), score_pct: Math.min(99, Math.round(score * 100)) }));
      });
    });
    pool.sort((a, b) => b.similarity - a.similarity);
    similarState = { targetId, targetName, items: pool.slice(0, 16) };
    openPopout();
    renderItems();
    return similarState;
  };

  /* ── Missing File Manager Modal ── */
  HX.openMissingFileManager = async function () {
    let missingList = [];
    const matchedMap = new Map();
    const sessionSources = [];
    if (S.session && Array.isArray(S.session.tracks)) {
      S.session.tracks.forEach((t) => {
        (t.clips || []).forEach((c) => {
          if (c && c.kind === 'audio' && (c.missing || c.offline || c.sourcePath)) {
            sessionSources.push({ id: c.id, name: c.source || c.name, path: c.sourcePath || c.path || '' });
          }
        });
      });
    }
    const canScanApi = !!(HX.api && HX.api.inApp && typeof HX.api.post === 'function');
    const hasDialog = typeof HX.dialog === 'function';
    if (!canScanApi) {
      missingList = sessionSources.filter((s) => !s.path || s.path.includes('missing'));
    } else if (!hasDialog) {
      try {
        const res = await HX.api.post('/api/daw/sounds/missing', { sources: sessionSources });
        if (res && Array.isArray(res.missing)) missingList = res.missing;
      } catch (_) {}
    }

    const folderInp = h('input', { type: 'text', placeholder: '/path/to/folder-to-search', 'aria-label': 'Folder to search for missing audio files', spellcheck: 'false' });
    const listBox = h('div.hx-missing-list');
    const statusEl = h('div.hx-missing-status', null,
      (canScanApi && hasDialog) ? 'Checking session audio files…'
        : (missingList.length ? (missingList.length + ' missing file(s) found') : 'All session audio files are online.'));

    function renderMissing() {
      if (listBox.replaceChildren) listBox.replaceChildren();
      else listBox.innerHTML = '';
      if (!missingList.length) {
        listBox.append(h('div.br-note', null, 'No missing audio files detected in this session.'));
        return;
      }
      missingList.forEach((m) => {
        const match = matchedMap.get(m.name);
        const manualInp = h('input.hx-missing-path', {
          type: 'text',
          value: match ? match.matched_path : '',
          placeholder: 'Manual replacement path…',
          'aria-label': 'Replacement path for ' + m.name,
          onchange: (e) => {
            const p = String(e.target.value || '').trim();
            if (p) matchedMap.set(m.name, { missing_name: m.name, matched_path: p, confidence: 1.0 });
            else matchedMap.delete(m.name);
          },
        });
        listBox.append(h('div.hx-missing-row' + (match ? '.matched' : ''), null,
          h('div.hx-missing-info', null,
            h('b', null, m.name),
            h('small', null, m.origin || 'Missing from session audio folder')),
          manualInp,
          match ? h('span.hx-missing-badge', null, 'Matched ' + Math.round((match.confidence || 0.9) * 100) + '%') : h('span.hx-missing-badge.off', null, 'Offline')));
      });
    }
    renderMissing();

    const searchBtn = h('button.btn', {
      type: 'button',
      onclick: async () => {
        const folder = String(folderInp.value || '').trim();
        if (!folder) { HX.toast && HX.toast('Enter a folder path to search'); return; }
        if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
          try {
            const r = await HX.api.post('/api/daw/sounds/missing', { action: 'search', missing: missingList, folder });
            ((r && r.matches) || []).forEach((mt) => matchedMap.set(mt.missing_name, mt));
            statusEl.textContent = matchedMap.size + ' of ' + missingList.length + ' matched in ' + folder;
            renderMissing();
          } catch (e) { HX.toast && HX.toast('Search failed: ' + e.message, 3400); }
        }
      },
    }, 'Auto-Search Folder');

    const body = h('div.hx-missing-mgr', null,
      statusEl,
      h('div.hx-missing-bar', null, folderInp, searchBtn),
      listBox);

    if (!hasDialog) return { missing: missingList, matches: Array.from(matchedMap.values()) };
    if (canScanApi) {
      HX.api.post('/api/daw/sounds/missing', { sources: sessionSources }).then((res) => {
        if (res && Array.isArray(res.missing)) missingList = res.missing;
        statusEl.textContent = missingList.length ? (missingList.length + ' missing file(s) found') : 'All session audio files are online.';
        renderMissing();
      }).catch(() => {
        statusEl.textContent = 'All session audio files are online.';
      });
    }
    const choice = await HX.dialog({
      title: 'Missing File Manager',
      body,
      buttons: [
        { label: 'Close', value: false },
        { label: 'Relink Matched Files', value: true, kind: 'primary' },
      ],
    });
    if (choice) {
      const relinks = Array.from(matchedMap.values());
      if (!relinks.length) {
        HX.toast && HX.toast('No matched files to relink yet');
      } else if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
        const r = await HX.api.post('/api/daw/sounds/relink', { relinks });
        const n = (r && r.relinked && r.relinked.length) || 0;
        HX.toast && HX.toast('Relinked ' + n + ' file' + (n === 1 ? '' : 's'));
        if (n > 0 && HX.reloadKeepingHistory) HX.reloadKeepingHistory().catch(() => {});
      }
    }
    return { choice, missing: missingList, matches: Array.from(matchedMap.values()) };
  };

  /* ── User Library Presets (.alc Clip / Track / Rack / Default Track) ── */
  async function saveCurrentPreset(kind) {
    const t = HX.track && HX.track(S.ui.trackId);
    const f = S.ui.clipId && HX.findClip && HX.findClip(S.ui.clipId);
    const defName = kind === 'default_track' ? 'Default Track'
      : kind === 'clip' ? ((f && f.clip ? f.clip.name : 'Clip') + ' Preset')
      : ((t ? t.name : 'Track') + ' ' + (kind === 'rack' ? 'Rack' : 'Preset'));
    let rawName = defName;
    if (kind !== 'default_track') {
      if (typeof HX.promptDialog === 'function') {
        rawName = await HX.promptDialog({ title: 'Save Preset', label: 'Preset name:', value: defName, confirmLabel: 'Save' });
      } else if (typeof prompt === 'function') {
        rawName = prompt('Preset name:', defName);
      }
    }
    const name = rawName != null ? String(rawName).trim() : '';
    if (!name) return null;
    const payload = kind === 'clip' && f && f.clip
      ? { clip: { name: f.clip.name, kind: f.clip.kind, len: f.clip.len, notes: f.clip.notes || [], pitch: f.clip.pitch || 0, gainDb: f.clip.gainDb || 0 } }
      : { track: t ? { name: t.name, kind: t.kind, color: t.color, faderDb: t.faderDb, pan: t.pan, devices: (t.devices || []).map((d) => ({ name: d.name, on: d.on })) } : {} };
    if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
      try {
        const res = await HX.api.post('/api/daw/sounds/presets', { action: 'save', name, kind, payload });
        if (res && Array.isArray(res.presets)) userPresets = res.presets;
        try { localStorage.setItem(PRESETS_STORAGE_KEY, JSON.stringify(userPresets)); } catch (_) {}
        HX.toast && HX.toast('Saved ' + name + ' to User Library');
        if (root && cat === 'user') renderItems();
        return res && res.preset;
      } catch (e) { HX.toast && HX.toast('Preset save failed: ' + e.message, 3200); return null; }
    }
    const entry = {
      id: kind === 'default_track' ? 'default_track' : ('preset_' + Date.now().toString(36)),
      name, kind, ext: kind === 'clip' ? '.alc' : '.hxtrack', payload,
    };
    userPresets = userPresets.filter((p) => p.id !== entry.id).concat([entry]);
    try { localStorage.setItem(PRESETS_STORAGE_KEY, JSON.stringify(userPresets)); } catch (_) {}
    HX.toast && HX.toast('Saved ' + name + ' (' + entry.ext + ') to User Library');
    if (root && cat === 'user') renderItems();
    return entry;
  }
  HX.userPresets = {
    list: () => userPresets.slice(),
    save: saveCurrentPreset,
  };
  const MOCK_SCAN_PROJECTS = [
    { path: '~/Music/Sets/Midnight Echoes Project/Midnight Echoes.als', name: 'Midnight Echoes', ext: '.als', daw: '.als Set', folder: '~/Music/Sets/Midnight Echoes Project', audio_folder: '~/Music/Sets/Midnight Echoes Project', importable: true, openable: false },
    { path: '~/Music/Projects/Velvet Horizon.logicx', name: 'Velvet Horizon', ext: '.logicx', daw: '.logicx Project', folder: '~/Music/Projects', audio_folder: '~/Music/Projects/Velvet Horizon.logicx', importable: true, openable: false },
    { path: '~/Documents/Media/Analog Drift/Analog Drift.rpp', name: 'Analog Drift', ext: '.rpp', daw: '.rpp Project', folder: '~/Documents/Media/Analog Drift', audio_folder: '~/Documents/Media/Analog Drift', importable: true, openable: false },
    { path: '~/Music/Sessions/Studio Vocal Session/Studio Vocal Session.ptx', name: 'Studio Vocal Session', ext: '.ptx', daw: '.ptx Session', folder: '~/Music/Sessions/Studio Vocal Session', audio_folder: '~/Music/Sessions/Studio Vocal Session', importable: true, openable: false },
    { path: '~/Music/Projects/Neon Trap 140/Neon Trap 140.flp', name: 'Neon Trap 140', ext: '.flp', daw: '.flp Project', folder: '~/Music/Projects/Neon Trap 140', audio_folder: '~/Music/Projects/Neon Trap 140', importable: false, openable: false },
    { path: '~/Music/Projects/Modular Pulse/Modular Pulse.bwproject', name: 'Modular Pulse', ext: '.bwproject', daw: '.bwproject Set', folder: '~/Music/Projects/Modular Pulse', audio_folder: '~/Music/Projects/Modular Pulse', importable: false, openable: false },
    { path: '~/Documents/Songs/Warm Keys Quartet/Warm Keys Quartet.song', name: 'Warm Keys Quartet', ext: '.song', daw: '.song Project', folder: '~/Documents/Songs/Warm Keys Quartet', audio_folder: '~/Documents/Songs/Warm Keys Quartet', importable: false, openable: false },
    { path: '~/Documents/Projects/Film Score Cue/Film Score Cue.cpr', name: 'Film Score Cue', ext: '.cpr', daw: '.cpr Project', folder: '~/Documents/Projects/Film Score Cue', audio_folder: '~/Documents/Projects/Film Score Cue', importable: false, openable: false },
  ];
  let mockExtProjects = [];
  function loadExternalProjects(force) {
    if (!HX.api || !HX.api.inApp) {
      extProjects = mockExtProjects.slice();
      if (root) { renderCats(); if (cat === 'extproj' || query) renderItems(); }
      return Promise.resolve(extProjects);
    }
    if (extLoading && !force) return Promise.resolve(extProjects);
    extLoading = true;
    const req = typeof HX.api.get === 'function'
      ? HX.api.get('/api/daw/external-projects')
      : (typeof HX.api.post === 'function' ? HX.api.post('/api/daw/external-projects', { action: 'list' }) : Promise.resolve(null));
    return Promise.resolve(req).then((r) => {
      if (r && Array.isArray(r.items)) extProjects = r.items;
      if (r && r.external_dir) extProjectsDir = r.external_dir;
      if (root) { renderCats(); if (cat === 'extproj' || query) renderItems(); }
      return extProjects;
    }, () => extProjects).then((res) => { extLoading = false; return res; });
  }
  /* put the app's lists into the browser. Places are real wherever the app is; Sounds, Drums, Clips and Samples only
     beside an engine (the practice song keeps its own made-up lists) */
  SN.fill = function () {
    const B = HX.BROWSER, d = SN.data;
    if (!d) { SN.load(); return; }
    Object.keys(B.items).forEach((k) => { if (k.startsWith('place:')) delete B.items[k]; });
    SN.byId = new Map();
    Object.keys(d.cats).forEach((k) => {
      if (!placeKey(k) && !HX.mcp.connected) return;
      B.items[k] = d.cats[k] || [];   /* beside an engine only what is on the disk is listed: never the practice song's made-up rows */
      (d.cats[k] || []).forEach((it) => SN.byId.set(it.id, it));
    });
    /* plug-ins found on the disk that the engine does not offer: listed greyed, never as if they could be added */
    const L = HX.liveEngine, on = HX.mcp.connected && L && L.plugins;
    const known = new Set((on ? L.plugins : []).map((p) => String(p.name).toLowerCase()));
    const off = (d.plugins || []).filter((p) => !known.has(p.name.toLowerCase()) && !/^hypnomix\b|^hx-/i.test(p.name));
    d.plugins_off = on ? off.length : 0;
    if (on) B.items.plug = (B.items.plug || []).filter((x) => typeof x === 'string').concat(off.map((p) => ({ name: p.name + ' (' + p.type + ')', sub: 'not scanned', off: true })));
    B.cats.forEach((c) => { if (HX.mcp.connected && B.items[c.id]) c.n = B.items[c.id].filter((x) => !x.off).length; });
  };
  const took = (d) => {
    SN.data = d; SN.error = ''; SN.at = Date.now();
    if (d && Array.isArray(d.presets)) {
      userPresets = d.presets;
      try { localStorage.setItem(PRESETS_STORAGE_KEY, JSON.stringify(userPresets)); } catch (_) {}
    }
    SN.fill();
    if (cat.startsWith('place:') && !d.cats[cat]) cat = 'afx';
    HX.emit('browser');
  };
  SN.load = function (force) {
    if (!HX.api || !HX.api.inApp) return Promise.resolve();
    if (SN.busy) return SN.busy;
    if (!force && SN.data && Date.now() - SN.at < 20000) return Promise.resolve();
    SN.busy = HX.api.post('/api/daw/sounds/list', {}).then(took, (e) => { SN.error = e.message; HX.log('err', 'sounds · ' + e.message); HX.emit('browser'); }).then(() => { SN.busy = null; });
    return SN.busy;
  };
  SN.setting = async function (key, value) {
    try { took(await HX.api.post('/api/daw/sounds/settings', { key, value })); } catch (e) { HX.toast('Not changed: ' + e.message, 3600); }
  };

  /* ── hearing one: one way for every row. The app sends at most a few seconds, already turned down; it is played
     here once, quieter still, and one stop control ends it ── */
  let actx = null, playingSrc = null, audSeq = 0, actxIdle = 0, actxSleeping = false;
  /* The preview's sound context is made and woken inside the click itself. Safari (and the app's own window on
     macOS 12) only starts audio from a user gesture: woken after the download instead, the context stayed asleep,
     resume() never settled, and the row sat on ■ for ever with no sound and no message. Safari also parks a
     context as "interrupted" (not "suspended") after another app or a sleep took the sound device. */
  function wakePreviewContext() {
    clearTimeout(actxIdle); actxIdle = 0;
    if (!actx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) throw new Error('this window cannot play audio');
      try { actx = new AC({ latencyHint: 'interactive' }); } catch (_) { actx = new AC(); }
    }
    if ((actx.state !== 'running' || actxSleeping) && actx.state !== 'closed' && actx.resume) {
      try { const p = actx.resume(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
    }
    return actx;
  }
  /* a running context keeps the sound device and its render thread awake in silence: rest it once nothing plays */
  function restPreviewContext() {
    clearTimeout(actxIdle);
    actxIdle = setTimeout(() => {
      actxIdle = 0;
      if (playingSrc || previewing || !actx || actx.state !== 'running' || !actx.suspend) return;
      try {
        actxSleeping = true;
        const p = actx.suspend(), woke = () => { actxSleeping = false; };
        if (p && p.then) p.then(woke, woke); else woke();
      } catch (_) { actxSleeping = false; }
    }, 4000);
  }
  function stopPreview() {
    audSeq++;
    if (playingSrc) { try { playingSrc.onended = null; playingSrc.stop(); } catch (e) {} }
    playingSrc = null; previewing = null;
    if (actx) restPreviewContext();
    updatePreviewUI();
  }
  async function playPreview(it) {
    if (!isSound(it)) return;
    if (previewing && previewing.id === it.id) return stopPreview();
    stopPreview();
    const my = audSeq;
    previewing = it; updatePreviewUI();
    try {
      wakePreviewContext();                 // inside the click, before anything is awaited
      const r = await fetch('/api/daw/sounds/preview', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hypnomix': window.HX_TOKEN || '' }, body: JSON.stringify({ id: it.id, bpm: HX.tempoOf ? HX.tempoOf(HX.pos()) : S.session.tempo, warped: previewWarped }) });
      if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error(j.error || r.statusText); }
      const raw = await r.arrayBuffer();
      if (my !== audSeq) return;
      wakePreviewContext();
      const buf = await actx.decodeAudioData(raw);
      if (my !== audSeq) return;
      wakePreviewContext();                 // a quick stop-then-play may have let it doze while this one decoded
      const src = actx.createBufferSource(), g = actx.createGain();
      g.gain.value = PREVIEW_GAIN; src.buffer = buf; src.connect(g); g.connect(actx.destination);
      src.onended = () => { if (playingSrc === src) stopPreview(); };
      src.start();
      playingSrc = src;
    } catch (e) { if (my === audSeq) { stopPreview(); HX.toast('No preview: ' + e.message, 3600); } }
  }
  function updatePreviewUI() {
    if (!prevBtn) return;
    const active = previewing || selected();
    const playing = !!previewing;
    prevBtn.textContent = playing ? '■' : '▶';
    prevBtn.disabled = !active;
    prevBtn.setAttribute('aria-label', playing ? 'Stop preview' : 'Preview the selected sound');
    prevBtn.classList.toggle('on', playing);
    if (prevName) prevName.textContent = active ? active.name : 'No sound selected';
    if (prevMeta) prevMeta.textContent = active ? fmtMeta(active) : '';
    if (list) HX.$$('.br-play', list).forEach((b) => { b.textContent = playing && b.dataset && b.dataset.id === previewing.id ? '■' : '▶'; });
  }
  HX.stopBrowserPreview = stopPreview;
  HX.playBrowserPreview = playPreview;
  HX.browserPreviewing = () => !!previewing;
  HX.browserPreviewId = () => (previewing && previewing.id) || null;
  HX.setBrowserPreviewWarped = function (on) {
    previewWarped = !!on;
    if (warpToggleBtn) {
      warpToggleBtn.textContent = previewWarped ? 'Warped' : 'Raw';
      warpToggleBtn.classList.toggle('on', previewWarped);
      warpToggleBtn.setAttribute('aria-pressed', String(previewWarped));
    }
    return previewWarped;
  };
  HX.getBrowserPreviewWarped = () => previewWarped;

  /* ── onto a track: the app gets the sound ready from its id (a built-in one is made at the session's tempo, a file
     is handed over or stretched), the engine imports it: one undo step ── */
  /* a row dropped on the arrangement (arrange.js): only a sound the app listed, found by its id; never a path the
     drag data names (another page can put anything in a drag) */
  HX.browserDropFile = function (dt) {
    let data = null;
    try { data = JSON.parse((dt && dt.getData(DRAG_TYPE)) || 'null'); } catch (e) { return null; }
    const it = data && typeof data.id === 'string' ? SN.byId.get(data.id) : null;
    return isSound(it) ? it : null;
  };
  let placing = false;
  HX.browserPlace = async function (it, where) {
    if (!isSound(it)) return null;
    if (!HX.mcp.connected) { HX.toast('Putting a sound on a track needs the engine: connect first', 3200); return null; }
    if (HX.editBlocked && HX.editBlocked()) { HX.toast(HX.editBlocked(), 3200); return null; }
    if (placing) { HX.toast('Still adding the last sound: try again in a moment', 2600); return null; }
    placing = true; stopPreview();
    try {
      HX.toast('Adding ' + it.name + '…', 60000);
      const p = await HX.api.post('/api/daw/sounds/place', { id: it.id, bpm: HX.tempoOf ? HX.tempoOf(where && Number.isFinite(where.beat) ? where.beat : HX.pos()) : S.session.tempo, rate: S.session.sampleRate });
      const t = where && where.trackId && HX.track(where.trackId);
      const importOpts = Object.assign({}, where || { beat: HX.pos() });
      if (it && (it.seconds || it.dur || it.duration)) {
        importOpts.fileMeta = [{ path: p.path, name: p.name || it.name, duration_s: Number(it.seconds || it.dur || it.duration) || 0, sample_rate: Number(it.sampleRate || it.sr || 0) || 0 }];
      }
      const r = await HX.importAudio([p.path], importOpts);
      const ok = r && r.imported && r.imported.length, bad = (r && r.failed) || [];
      if (!r || !r._tempoToastShown) {
        HX.toast(ok ? 'Added ' + p.name + (t && t.kind === 'audio' && !importOpts.forceNewTracks ? ' to ' + t.name : ' on a new track') + (p.note ? ' · ' + p.note : '') : 'Not added' + (bad.length ? ': ' + (bad[0].error || bad[0].reason || JSON.stringify(bad[0])) : ''), p.note ? 6000 : 3600);
      }
      if (ok) SN.load(true);
      return r;
    } catch (e) { HX.toast('Not added: ' + e.message, 4200); HX.log('err', 'sound · ' + e.message); return null; } finally { placing = false; }
  };
  /* Enter on a focused row: onto the selected audio track at the playhead (a new track when there is none) */
  HX.browserImport = (it) => HX.browserPlace(it, { trackId: S.ui.trackId, beat: HX.pos() });

  function askAddPlace() {
    if (!HX.api || !HX.api.inApp) return HX.toast('Adding folders needs HypnoDAW');
    const pathIn = h('input', { type: 'text', placeholder: '/path/to/samples', 'aria-label': 'Folder path' });
    const nameIn = h('input', { type: 'text', placeholder: 'Optional label', 'aria-label': 'Place name' });
    const body = h('div.dlg-form', null,
      h('label', null, 'Folder path', pathIn),
      h('label', null, 'Name (optional)', nameIn));
    HX.dialog({
      title: 'Add folder to Places',
      body,
      buttons: [
        { label: 'Cancel', value: false },
        {
          label: 'Add folder', primary: true, value: true,
          onClick: async () => {
            const p = pathIn.value.trim();
            if (!p) { HX.toast('Enter a folder path'); return false; }
            try {
              const r = await HX.api.post('/api/daw/places', { action: 'add', path: p, name: nameIn.value.trim() || undefined });
              const added = r && Array.isArray(r.places) && r.places[r.places.length - 1];
              if (added) cat = 'place:' + added.id;
              await SN.load(true);
              return true;
            } catch (e) {
              HX.toast(e.message || 'Could not add folder', 3600);
              return false;
            }
          },
        },
      ],
    });
  }
  async function removePlace(p) {
    if (!HX.api || !HX.api.inApp) return;
    try {
      await HX.api.post('/api/daw/places', { action: 'remove', id: p.id.replace(/^place:/, '') });
      if (cat === p.id) cat = 'afx';
      await SN.load(true);
    } catch (e) {
      HX.toast(e.message || 'Could not remove folder', 3200);
    }
  }

  function shortPath(p) {
    const s = String(p || '');
    if (!s) return '';
    const parts = s.split(/[\\/]/).filter(Boolean);
    return parts.length <= 3 ? s : '…/' + parts.slice(-3).join('/');
  }

  async function openOrImportExtProject(it) {
    if (!it) return;
    const targetPath = it.source_path || it.path;
    if (it.openable) {
      if (!HX.api || !HX.api.inApp) {
        HX.toast('Demo mode: opening session ' + it.name, 3000);
        return;
      }
      if (HX.menuSession) await HX.menuSession({ op: 'open', path: it.path });
      return;
    }
    if (it.importable) {
      if (!HX.api || !HX.api.inApp) {
        HX.toast('Demo mode: importing ' + it.name + ' (' + (it.daw || it.ext) + ') into a new HypnoDAW session', 3400);
        return;
      }
      if (HX.importProject) {
        await HX.importProject(targetPath, true).catch((e) => HX.toast('Could not import: ' + e.message, 6000));
      }
      return;
    }
    if (it.audio_folder) {
      await browseExternalProjectAudio(it);
      return;
    }
    HX.toast((it.daw || it.ext) + ' project linked in External Projects — export stems, AAF, or .dawproject to import tracks', 4200);
  }

  async function browseExternalProjectAudio(it) {
    if (!it || !it.audio_folder) return;
    if (!HX.api || !HX.api.inApp) {
      pick('samples');
      HX.toast('Browsing project audio stems for ' + it.name, 3000);
      return;
    }
    try {
      const r = await HX.api.post('/api/daw/places', {
        action: 'add',
        path: it.audio_folder,
        name: it.name + ' Audio',
      });
      const pid = (r && r.place_id)
        || (r && Array.isArray(r.places) && r.places.length ? r.places[r.places.length - 1].id : null);
      await SN.load(true);
      if (pid) {
        pick('place:' + pid);
        HX.toast('Browsing audio in ' + it.name + ' — press ▶ to preview or drag stems onto tracks', 3400);
      }
    } catch (e) {
      const xkey = it.id ? ('xprj:' + it.id) : null;
      if (xkey && SN.data && SN.data.cats && SN.data.cats[xkey]) {
        pick(xkey);
        return;
      }
      HX.toast(e.message || 'Could not open project audio folder', 3600);
    }
  }

  async function removeExternalProject(it) {
    if (!it) return;
    if (!HX.api || !HX.api.inApp) {
      mockExtProjects = mockExtProjects.filter((x) => x.id !== it.id && x.path !== it.path);
      await loadExternalProjects(true);
      HX.toast('Removed ' + it.name + ' from External Projects', 2400);
      return;
    }
    try {
      const r = await HX.api.post('/api/daw/external-projects', { action: 'remove', id: it.id, path: it.path });
      if (r && Array.isArray(r.items)) extProjects = r.items;
      await SN.load(true);
      if (root) { renderCats(); renderItems(); }
      HX.toast('Removed ' + it.name + ' from External Projects', 2400);
    } catch (e) {
      HX.toast(e.message || 'Could not remove project', 3200);
    }
  }

  async function askScanDawProjects() {
    let scannedProjects = [];
    const selectedPaths = new Set();
    let filterQ = '';
    let dawFilter = 'all';
    let scanning = false;
    let primaryBtn = null;
    let cancelBtnEl = null;

    const searchIn = h('input', {
      type: 'search',
      placeholder: 'Filter projects by name, DAW, or folder…',
      'aria-label': 'Filter DAW projects',
      oninput: (e) => {
        filterQ = String(e.target.value || '').trim().toLowerCase();
        drawList();
      },
    });
    const folderIn = h('input', {
      type: 'text',
      placeholder: 'Custom folder path (optional)…',
      'aria-label': 'Custom folder path to scan',
      spellcheck: 'false',
    });
    const scanCustomBtn = h('button.btn.sm', {
      type: 'button',
      onclick: () => {
        const f = String(folderIn.value || '').trim();
        runScan(f || null);
      },
    }, 'Scan');
    const scanFolderBtn = h('button.btn.sm', {
      type: 'button',
      onclick: async () => {
        if (HX.api && HX.api.inApp) {
          let chosen = '';
          if (typeof HX.pickPath === 'function') {
            chosen = await HX.pickPath('folder').catch(() => '');
          }
          if (!chosen) {
            const res = await HX.api.post('/api/daw/pick', { mode: 'folder' }).catch(() => null);
            chosen = (res && res.path) ? String(res.path).trim() : '';
          }
          if (chosen) {
            folderIn.value = chosen;
            await runScan(chosen);
            return;
          }
        }
        const typed = String(folderIn.value || '').trim();
        if (typed) {
          await runScan(typed);
        } else {
          folderIn.focus();
          if (!HX.api || !HX.api.inApp) {
            folderIn.value = '~/Music';
            await runScan('~/Music');
          } else {
            HX.toast('Type a folder path and click Scan', 2800);
          }
        }
      },
    }, 'Scan Folder…');

    const pillsWrap = h('div.dlg-daw-pills');
    const modeSel = h('select', { 'aria-label': 'External Projects storage mode' },
      h('option', { value: 'link' }, 'Link in External Projects (fast, 0 MB)'),
      h('option', { value: 'copy' }, 'Copy into External Projects'));

    const statusMeta = h('span.dlg-daw-meta', { style: { marginLeft: 'auto' } }, 'Scanning…');
    const listWrap = h('div.dlg-daw-list');

    function visibleProjects() {
      return scannedProjects.filter((p) => {
        if (dawFilter !== 'all' && (p.daw || 'Other DAW') !== dawFilter) return false;
        if (!filterQ) return true;
        const hay = ((p.name || '') + ' ' + (p.daw || '') + ' ' + (p.ext || '') + ' ' + (p.folder || '') + ' ' + (p.path || '')).toLowerCase();
        return hay.includes(filterQ);
      });
    }

    const selAllBtn = h('button.btn.sm', {
      type: 'button',
      onclick: () => {
        visibleProjects().forEach((p) => selectedPaths.add(p.path));
        drawList();
      },
    }, 'Select All');
    const selNoneBtn = h('button.btn.sm', {
      type: 'button',
      onclick: () => {
        const vis = visibleProjects();
        if (vis.length && vis.length < scannedProjects.length) vis.forEach((p) => selectedPaths.delete(p.path));
        else selectedPaths.clear();
        drawList();
      },
    }, 'Select None');

    function syncStatus() {
      statusMeta.textContent = scanning
        ? 'Scanning computer for DAW projects…'
        : (selectedPaths.size + ' selected · ' + scannedProjects.length + ' found');
      if (primaryBtn) {
        primaryBtn.textContent = selectedPaths.size > 0
          ? 'Bring into External Projects (' + selectedPaths.size + ')'
          : 'Bring into External Projects';
      }
    }

    function drawPills() {
      pillsWrap.replaceChildren();
      const counts = new Map();
      scannedProjects.forEach((p) => {
        const dName = p.daw || 'Other DAW';
        counts.set(dName, (counts.get(dName) || 0) + 1);
      });
      if (dawFilter !== 'all' && !counts.has(dawFilter)) dawFilter = 'all';
      pillsWrap.append(h('button.dlg-daw-pill' + (dawFilter === 'all' ? '.on' : ''), {
        type: 'button',
        onclick: () => { dawFilter = 'all'; drawPills(); drawList(); },
      }, 'All (' + scannedProjects.length + ')'));
      Array.from(counts.keys()).sort().forEach((dName) => {
        pillsWrap.append(h('button.dlg-daw-pill' + (dawFilter === dName ? '.on' : ''), {
          type: 'button',
          onclick: () => { dawFilter = dName; drawPills(); drawList(); },
        }, dName + ' (' + counts.get(dName) + ')'));
      });
    }

    function drawList() {
      listWrap.replaceChildren();
      syncStatus();
      if (scanning) {
        listWrap.append(h('div.dlg-daw-empty', null, 'Scanning ~/Music, ~/Desktop, ~/Documents, and ~/Downloads for DAW projects…'));
        return;
      }
      const vis = visibleProjects();
      if (!vis.length) {
        listWrap.append(h('div.dlg-daw-empty', null,
          scannedProjects.length
            ? 'No DAW projects match your current filter.'
            : 'No DAW projects found in default folders yet — type a folder path above or click Scan Folder…'));
        return;
      }
      vis.forEach((proj) => {
        const isChecked = selectedPaths.has(proj.path);
        const chk = h('input', { type: 'checkbox', 'aria-label': 'Select ' + proj.name });
        chk.checked = isChecked;
        const toggle = () => {
          if (selectedPaths.has(proj.path)) selectedPaths.delete(proj.path);
          else selectedPaths.add(proj.path);
          const nowOn = selectedPaths.has(proj.path);
          chk.checked = nowOn;
          row.classList.toggle('sel', nowOn);
          syncStatus();
        };
        chk.addEventListener('click', (e) => { e.stopPropagation(); toggle(); });

        const canAct = !!(proj.importable || proj.openable);
        const impBtn = canAct ? h('button.snap-go.br-imp-go', {
          type: 'button',
          title: (proj.openable ? 'Open ' : 'Import ') + proj.name + ' directly in HypnoDAW now',
          onclick: (e) => {
            e.stopPropagation();
            if (cancelBtnEl) cancelBtnEl.click();
            openOrImportExtProject(proj);
          },
        }, 'Import Now') : null;

        const row = h('div.dlg-daw-row' + (isChecked ? '.sel' : ''), {
          onclick: toggle,
        },
          chk,
          h('div.dlg-daw-main', null,
            h('div.dlg-daw-title', null,
              h('b', null, proj.name),
              h('span.br-daw-badge', null, proj.daw || proj.ext),
              proj.already_added ? h('span.br-daw-badge.added', null, 'Already added') : null),
            h('div.dlg-daw-meta', { title: proj.path }, (proj.ext || '') + ' · ' + shortPath(proj.folder || proj.path))),
          impBtn);
        listWrap.append(row);
      });
    }

    async function runScan(customFolder) {
      scanning = true;
      drawList();
      try {
        if (HX.api && HX.api.inApp) {
          const payload = customFolder ? { action: 'scan', folder: customFolder } : { action: 'scan' };
          const r = await HX.api.post('/api/daw/external-projects', payload);
          scannedProjects = (r && Array.isArray(r.projects)) ? r.projects : [];
          if (r && Array.isArray(r.items)) extProjects = r.items;
          if (r && r.external_dir) extProjectsDir = r.external_dir;
        } else {
          const existingSet = new Set(mockExtProjects.map((x) => x.source_path || x.path));
          scannedProjects = MOCK_SCAN_PROJECTS.map((p) => Object.assign({}, p, {
            already_added: existingSet.has(p.path),
          }));
        }
        selectedPaths.clear();
        scannedProjects.forEach((p) => {
          if (!p.already_added) selectedPaths.add(p.path);
        });
      } catch (e) {
        HX.toast(e.message || 'Scan failed', 3600);
      } finally {
        scanning = false;
        drawPills();
        drawList();
      }
    }

    const wrap = h('div.dlg-daw-scan', null,
      h('div.dlg-daw-toolbar', null, searchIn, folderIn, scanCustomBtn, scanFolderBtn),
      pillsWrap,
      h('div.dlg-daw-toolbar', null, selAllBtn, selNoneBtn, modeSel, statusMeta),
      listWrap);

    const dlgPromise = HX.dialog({
      title: 'Scan Computer for DAW Projects',
      cancel: null,
      body: wrap,
      buttons: [
        { label: 'Cancel', value: null },
        { label: 'Bring into External Projects', value: 'add', kind: 'primary', focus: true },
      ],
    });

    const ovEl = wrap.closest ? wrap.closest('.hx-confirm') : null;
    if (ovEl) {
      cancelBtnEl = ovEl.querySelector('.row .btn:not(.primary)');
      primaryBtn = ovEl.querySelector('.row .btn.primary');
      if (primaryBtn) {
        primaryBtn.addEventListener('click', (ev) => {
          if (!selectedPaths.size) {
            ev.preventDefault();
            ev.stopImmediatePropagation();
            HX.toast('Select at least one DAW project first', 2800);
          }
        }, true);
      }
    }

    runScan(null);

    const choice = await dlgPromise;
    if (choice !== 'add' || !selectedPaths.size) return null;
    const paths = Array.from(selectedPaths);
    const mode = modeSel.value || 'link';
    if (HX.api && HX.api.inApp) {
      try {
        const res = await HX.api.post('/api/daw/external-projects', { action: 'add', paths, mode });
        if (res && Array.isArray(res.items)) extProjects = res.items;
        if (res && res.external_dir) extProjectsDir = res.external_dir;
        const addedN = (res && typeof res.added === 'number') ? res.added : paths.length;
        await SN.load(true);
        pick('extproj');
        HX.toast('Added ' + addedN + ' DAW project' + (addedN === 1 ? '' : 's') + ' to External Projects', 3600);
        return res;
      } catch (e) {
        HX.toast('Could not add DAW projects: ' + e.message, 4000);
        return null;
      }
    } else {
      let addedN = 0;
      paths.forEach((pth) => {
        if (mockExtProjects.some((x) => x.source_path === pth || x.path === pth)) return;
        const src = scannedProjects.find((x) => x.path === pth);
        if (!src) return;
        mockExtProjects.push({
          id: 'ep_mock_' + Math.random().toString(36).slice(2, 8),
          name: src.name,
          path: src.path,
          source_path: src.path,
          external_path: extProjectsDir + '/' + (src.daw || 'DAW') + ' - ' + src.name + '/' + src.name + src.ext,
          audio_folder: src.audio_folder || '',
          daw: src.daw,
          ext: src.ext,
          importable: !!src.importable,
          openable: !!src.openable,
          link_mode: mode,
          exists: true,
        });
        addedN++;
      });
      await loadExternalProjects(true);
      pick('extproj');
      HX.toast('Added ' + addedN + ' DAW project' + (addedN === 1 ? '' : 's') + ' to External Projects', 3600);
      return { ok: true, added: addedN, items: extProjects };
    }
  }
  HX.openDawProjectScanner = askScanDawProjects;
  HX.loadExternalProjects = loadExternalProjects;

  function hasTool(name) {
    if (HX.mcp && HX.mcp.connected) return HX.mcp.has(name);
    return !!(HX.mockPluginTools);
  }
  function pluginsFeatureEnabled() {
    return hasTool('plugin_list_available');
  }
  function callPluginTool(name, args) {
    if (HX.mcp && HX.mcp.connected) return HX.mcp.call(name, args || {});
    if (HX.mockPluginTools) return HX.mockPluginTools.call(name, args || {});
    return Promise.reject(new Error('Tool unavailable: ' + name));
  }

  async function refreshPlugins() {
    if (!pluginsFeatureEnabled()) {
      scannedPlugins = [];
      if (cat === 'plug') cat = 'afx';
      if (root) { renderCats(); renderItems(); }
      return;
    }
    try {
      const [avail, status, blk] = await Promise.all([
        callPluginTool('plugin_list_available', {}),
        hasTool('plugin_scan_status') ? callPluginTool('plugin_scan_status', {}).catch(() => null) : Promise.resolve(null),
        hasTool('plugin_blocklist') ? callPluginTool('plugin_blocklist', {}).catch(() => null) : Promise.resolve(null),
      ]);
      const byId = new Map();
      ((avail && avail.plugins) || []).forEach((p) => {
        if (p.hidden || p.status === 'hidden' || p.status === 'concealed') return;
        const id = p.pluginId || p.uniqueId || p.name;
        byId.set(id, Object.assign({
          pluginId: p.pluginId || id,
          uniqueId: p.uniqueId || id,
          name: p.name,
          format: p.format || p.typeLabel || p.type || 'Other',
          type: p.type || p.format || '',
          category: p.category || (p.isInstrument ? 'Instrument' : p.isEffect ? 'Effect' : 'Other'),
          maker: p.maker || p.creator || '',
          status: p.status || 'ok',
          reason: p.reason || '',
        }, p));
      });
      /* the engine keys its blocklist and watchdog list by the plug-in's uniqueId and its scan failures by path,
         while the list's pluginId is "type:uniqueId": find a listed plug-in by any of the three */
      const alias = new Map();
      byId.forEach((p) => [p.pluginId, p.uniqueId, p.path].forEach((k) => { if (k && !alias.has(k)) alias.set(k, p); }));
      const arr = (v) => (Array.isArray(v) ? v : []);
      const bypassed = arr(status && status.bypassed).map((b) => Object.assign({ status: 'failed' }, b));   /* scan_status: plug-ins the watchdog switched off */
      const failed = arr(status && status.failed).map((f) => {                                               /* scan_status: files the last scan could not load */
        const base = String(f.path || '').split(/[\\/]/).filter(Boolean).pop() || 'Plug-in';
        return Object.assign({}, f, { id: f.path, name: base.replace(/\.[A-Za-z0-9]+$/, ''), format: String(f.format || 'Other').toUpperCase(),
          status: f.status === 'blacklisted' ? 'blocklisted' : 'failed', reason: f.reason || 'Scan failed' });
      });
      arr(blk && (blk.entries || blk.plugins)).concat(bypassed, failed).forEach((b) => {
        const id = b.pluginId || b.uniqueId || b.id || b.name;
        const prev = byId.get(id) || alias.get(id) || alias.get(b.uniqueId) || alias.get(b.path);
        if (prev) {
          prev.status = b.status || 'blocklisted';
          prev.reason = b.reason || prev.reason || 'Blocklisted';
        } else {
          const row = {
            pluginId: id,
            uniqueId: b.uniqueId || id,
            name: b.name || id,
            format: b.format || b.type || 'Other',
            type: b.type || b.format || '',
            category: b.category || 'Other',
            maker: b.maker || '',
            status: b.status || 'blocklisted',
            reason: b.reason || 'Blocklisted',
          };
          byId.set(id, row);
          [id, b.uniqueId, b.path].forEach((k) => { if (k && !alias.has(k)) alias.set(k, row); });
        }
      });
      scannedPlugins = Array.from(byId.values());
      if (status) scanStatus = Object.assign({ scanning: false, scanned: scannedPlugins.length, total: scannedPlugins.length, current: '' }, normScan(status));
      if (root) { renderCats(); renderItems(); }
      if (scanStatus.scanning) scheduleScanPoll();
    } catch (e) {
      if (HX.log) HX.log('err', 'plugin_list_available · ' + e.message);
      if (root) { renderCats(); renderItems(); }   /* the other lists (live.js filled them) are still shown */
    }
  }

  /* the engine's plugin_scan_status: { scanning, currentPlugin, counts: {au, vst3, ...} } (no total); older shapes carry scanned/total/current */
  function normScan(st) {
    const o = Object.assign({}, st);
    if (st.currentPlugin != null && o.current == null) o.current = st.currentPlugin;
    if (st.counts && typeof st.counts === 'object' && o.scanned == null) {
      o.scanned = Object.keys(st.counts).reduce((a, k) => a + (Number(st.counts[k]) || 0), 0);
    }
    return o;
  }

  async function notifyLivePluginsRefresh() {
    const fn = (HX.live && typeof HX.live.refreshPlugins === 'function' && HX.live.refreshPlugins)
      || (HX.liveEngine && typeof HX.liveEngine.refreshPlugins === 'function' && HX.liveEngine.refreshPlugins);
    if (!fn) return;
    try { await fn(); } catch (e) { if (HX.log) HX.log('err', 'refreshPlugins · ' + e.message); }
  }

  let checkingNewPlugins = false, checkedNewThisConn = false, pendingLiveRefresh = false;
  async function checkNewPlugins(force) {
    if (!HX.api || !HX.api.inApp || typeof HX.api.post !== 'function') return null;
    if (checkingNewPlugins) return null;
    if (!force && checkedNewThisConn) return null;
    checkingNewPlugins = true;
    checkedNewThisConn = true;
    try {
      const r = await HX.api.post('/api/daw/plugins/check-new', {});
      if (!r || typeof r !== 'object') return r;
      const isScanning = !!(r.rescan_started || r.scanning || (r.rescan && r.rescan.scanning) || (r.status && r.status.scanning));
      const hasNew = !!(
        r.rescan_started || r.changed || r.rescanned || r.triggered || r.started || isScanning
        || (Array.isArray(r.added) && r.added.length)
        || (Array.isArray(r.new_plugins) && r.new_plugins.length)
        || (Array.isArray(r.newPlugins) && r.newPlugins.length)
        || (typeof r.newCount === 'number' && r.newCount > 0)
      );
      if (isScanning && hasTool('plugin_scan_status')) {
        pendingLiveRefresh = true;
        scanStatus = Object.assign({}, scanStatus, { scanning: true });
        if (root && cat === 'plug') renderItems();
        scheduleScanPoll();
      } else if (hasNew) {
        pendingLiveRefresh = false;
        await refreshPlugins();
        await notifyLivePluginsRefresh();
      }
      return r;
    } catch (_) {
      return null;
    } finally {
      checkingNewPlugins = false;
    }
  }

  function scheduleScanPoll() {
    clearTimeout(scanTimer);
    if (!hasTool('plugin_scan_status')) return;
    scanTimer = setTimeout(async () => {
      try {
        const wasScanning = !!scanStatus.scanning;
        const st = await callPluginTool('plugin_scan_status', {});
        if (st) scanStatus = Object.assign({}, scanStatus, normScan(st), rescanBusy ? { scanning: true } : {});
        if (root && cat === 'plug') renderItems();
        if (scanStatus.scanning) scheduleScanPoll();
        else {
          const shouldLiveRefresh = wasScanning || pendingLiveRefresh;
          pendingLiveRefresh = false;
          await refreshPlugins();
          if (shouldLiveRefresh) await notifyLivePluginsRefresh();
        }
      } catch (e) { pendingLiveRefresh = false; scanStatus.scanning = false; if (root && cat === 'plug') renderItems(); }
    }, 120);
  }

  async function rescanPlugins() {
    if (!hasTool('plugin_rescan') || scanStatus.scanning) return;
    try {
      /* the engine's plugin_rescan starts the scan and returns ({started: true}); scan_status then says scanning until it is done.
         Progress shows at once and the poll keeps going while scan_status says scanning */
      pendingLiveRefresh = true;
      scanStatus = Object.assign({}, scanStatus, { scanning: true, scanned: 0, total: 0, current: '' });
      if (root) renderItems();
      rescanBusy = true;
      scheduleScanPoll();
      const r = await callPluginTool('plugin_rescan', {});
      rescanBusy = false;
      if (r && r.total) scanStatus.total = r.total;
      if (!(r && r.scanning)) {
        pendingLiveRefresh = false;
        scanStatus.scanning = false;
        clearTimeout(scanTimer);
        await refreshPlugins();
        await notifyLivePluginsRefresh();
      }
    } catch (e) {
      pendingLiveRefresh = false; rescanBusy = false; scanStatus.scanning = false; clearTimeout(scanTimer); if (root) renderItems();
      if (HX.toast) HX.toast('Rescan failed: ' + e.message, 3200);
    }
  }

  async function insertPlugin(track, p) {
    if (!p) return;
    if (p.status === 'failed' || p.status === 'blocklisted') {
      if (HX.toast) HX.toast(p.name + ': ' + (p.reason || p.status), 3200);
      return;
    }
    const t = track || HX.track(S.ui.trackId);
    if (!t) return HX.toast && HX.toast('Pick a track first');
    if (HX.mcp && HX.mcp.connected) {
      /* through live.js: checks the edit lock, reads the chain back and records one undo step (plugChain) */
      if (HX.liveEngine && HX.liveEngine.addPlugin) return HX.liveEngine.addPlugin(t, p, { viaAdd: HX.mcp.has('plugin_add') });
      return false;
    }
    try {
      await callPluginTool('plugin_add', { id: t.id, pluginId: p.pluginId, uniqueId: p.uniqueId, type: p.type, name: p.name });
      HX.log && HX.log('mock', 'plugin_add ' + JSON.stringify({ id: t.id, pluginId: p.pluginId }));
      HX.toast && HX.toast('Added ' + p.name + ' to ' + t.name);
      S.ui.bottom = 'devices'; HX.emit('devices', t.id); HX.emit('session-light');
      return true;
    } catch (e) {
      HX.toast && HX.toast('Could not add ' + p.name + ': ' + e.message, 3200);
      return false;
    }
  }
  HX.insertPlugin = insertPlugin;   /* resolves to true when the plug-in is on the track */
  /* the engine's own synth and looper, by the names and ids its plug-in list gives them */
  HX.ENGINE_PLUGINS = {
    synth: { name: 'HypnoMix Synth', pluginId: 'lv2:urn:hypnomix:synth', uniqueId: 'urn:hypnomix:synth', type: 'lv2', format: 'LV2', isInstrument: true },
    looper: { name: 'HypnoMix Looper', pluginId: 'lv2:urn:hypnomix:looper', uniqueId: 'urn:hypnomix:looper', type: 'lv2', format: 'LV2', isEffect: true },
  };

  /* ── HypnoMix Turnaround in Studio is the real Lua plug-in (hypnomix/ardour/lua/hypnomix_turnaround.lua):
     its Preset control (index 22) picks one of the 16 built-in presets inside the DSP, Mode (index 31) selects
     Predictable / Random / Echo Throws, and Fill Now (index 10) triggers a fill immediately each time its value
     changes, so a press adds 1 and wraps 1000 → 0 (it never gets stuck). */
  const TA = (HX.turnaround = {
    NAME: 'HypnoMix Turnaround', PRESET_INDEX: 22, FILL_INDEX: 10, FILL_MAX: 1000, MODE_INDEX: 31,
    PRESETS: [
      'Custom', 'Subtle Groove', 'Club Build', 'Dub Throw', 'Glitch Hop', 'Trance Lift', 'Vinyl DJ', 'Wild Break',
      'Classic Snare Roll', 'Reverse Suck-Back', 'Tape Stop & Drop', 'Echo Throw Randomizer', 'Ping-Pong Scatter',
      'Tape Echo Throws', 'Spiral Echo Riser', 'Gate & Jet Turn', 'Four-Bar Pocket Fill',
    ],
  });
  /* what each built-in preset sets for the fill timeline (Phrase bars, Where steps, Grow), as in hypnomix_turnaround.lua */
  TA.PRESET_SETTINGS = {
    1: { phrase: 8, where: 4, grow: true }, 2: { phrase: 4, where: 8, grow: true }, 3: { phrase: 8, where: 8, grow: false },
    4: { phrase: 4, where: 8, grow: true }, 5: { phrase: 8, where: 16, grow: true }, 6: { phrase: 4, where: 8, grow: true },
    7: { phrase: 4, where: 16, grow: true }, 8: { phrase: 4, where: 8, grow: true }, 9: { phrase: 4, where: 8, grow: false },
    10: { phrase: 4, where: 8, grow: false }, 11: { phrase: 4, where: 4, grow: false }, 12: { phrase: 4, where: 4, grow: false },
    13: { phrase: 4, where: 8, grow: false }, 14: { phrase: 4, where: 8, grow: true }, 15: { phrase: 4, where: 8, grow: true },
    16: { phrase: 4, where: 8, grow: false },
  };
  TA.nextFill = (v) => { const n = Math.round(+v || 0); return n >= TA.FILL_MAX || n < 0 ? 0 : n + 1; };
  TA.real = () => !!(HX.mcp && HX.mcp.connected && HX.liveEngine && HX.liveEngine.pluginByName && HX.liveEngine.pluginByName(TA.NAME));
  /* the plug-in index of the last Turnaround on a track, from the engine (null when the track has none) */
  TA.find = async function (t) {
    const info = await HX.mcp.call('track_get_info', { id: t.id });
    const hit = ((info && info.plugins) || []).filter((x) => (x.displayName || x.name) === TA.NAME).pop();
    return hit ? hit.index : null;
  };
  TA.setPreset = (t, pluginIndex, n) => HX.mcp.call('plugin_set_parameter_by_index_value', { id: t.id, pluginIndex, parameterIndex: TA.PRESET_INDEX, value: n });
  TA.fillNow = async function (t, pluginIndex) {
    if (pluginIndex == null) pluginIndex = await TA.find(t);
    if (pluginIndex == null) return false;
    let cur = 0;
    try {
      const desc = await HX.mcp.call('plugin_get_description', { id: t.id, pluginIndex });
      const q = ((desc && desc.parameters) || []).find((x) => x.index === TA.FILL_INDEX);
      if (q && q.currentValue != null) cur = q.currentValue;
    } catch (e) {}
    await HX.mcp.call('plugin_set_parameter_by_index_value', { id: t.id, pluginIndex, parameterIndex: TA.FILL_INDEX, value: TA.nextFill(cur) });
    return true;
  };
  /* a preset row of the Browser: add Turnaround to the selected track, then pick the preset inside the plug-in */
  TA.addWithPreset = async function (n) {
    const t = HX.track(S.ui.trackId);
    if (!t || !t.real) return HX.toast('Pick a track of the engine’s session first');
    const p = HX.liveEngine.pluginByName(TA.NAME);
    if (!p) return HX.toast(TA.NAME + ' is not in this engine yet: restart Studio so it copies the HypnoMix scripts', 4200);
    if (HX.editBlocked && HX.editBlocked()) return HX.toast(HX.editBlocked(), 3600);
    const count = async () => { const i = await HX.mcp.call('track_get_info', { id: t.id }); return ((i && i.plugins) || []).filter((x) => (x.displayName || x.name) === TA.NAME).length; };
    const before = await count();
    await HX.liveEngine.addPlugin(t, p);
    /* only the new one gets the preset: when the add failed or was refused, a Turnaround already there stays as it was */
    if ((await count()) <= before) return;
    const ix = await TA.find(t);
    if (ix == null) return;
    try {
      await TA.setPreset(t, ix, n);
      /* the undo entry addPlugin wrote holds Preset 0: give it the preset, so Undo → Redo brings this one back */
      const h = S.history[S.history.length - 1];
      const op = h && h.ops && h.ops[0];
      if (op && op.param === 'plugChain' && op.trackId === t.id && op.after && op.after.index === ix && Array.isArray(op.after.params)) {
        const q = op.after.params.find((x) => x[0] === TA.PRESET_INDEX);
        if (q) q[1] = n; else op.after.params.push([TA.PRESET_INDEX, n]);
      }
      HX.toast('Turnaround preset: ' + TA.PRESETS[n], 2200); HX.emit('devices', t.id);
    } catch (e) { HX.toast('Preset not set: ' + e.message, 3600); }
  };
  /* the Turnaround row is followed by its 16 presets (as Live lists a device's presets under it), only beside a real one */
  function withTurnaroundPresets(rows) {
    if (cat !== 'hx' || !TA.real()) return rows;
    const out = [];
    rows.forEach((r) => {
      out.push(r);
      if (r && r.name === TA.NAME && r.taPreset == null) {
        TA.PRESETS.forEach((pn, n) => { if (n) out.push({ name: 'Turnaround · ' + pn, sub: 'Preset', taPreset: n, _type: r._type, group: r.group }); });
      }
    });
    return out;
  }
  HX.refreshBrowserPlugins = refreshPlugins;
  HX.rescanBrowserPlugins = rescanPlugins;
  HX.checkNewPlugins = checkNewPlugins;

  /* ── the pop-out: a folder's items open beside the column (the column itself keeps only the folders, so the room
     below them is AI Chat's). It stays open until ×, Esc, the folder is clicked again or a click lands elsewhere; its
     right edge resizes it (scale- and viewport-aware, kept), and its items are sorted by type (Live's way) or by name. ── */
  let pop = null, popTitle = null, popCount = null, popOpen = false, sortMode = 'type';
  let popDragW = null, sessionPopW = null, sessionBrowserW = null, sidecolRo = null;
  function sidebarBounds() {
    const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1.5;
    const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
    const minW = Math.round(Math.max(210, 200 * Math.min(1.4, sc)));
    const maxW = Math.max(minW, Math.min(Math.round(420 * Math.min(1.2, Math.max(1, sc))), Math.floor(vw * 0.34), vw - 520));
    return { minW, maxW };
  }
  function syncSidebarWidth() {
    const app = HX.$('#app');
    if (!app || !app.style) return;
    const { minW, maxW } = sidebarBounds();
    if (app.dataset) delete app.dataset.brAutoClamp;
    const targetW = sessionBrowserW != null && Number.isFinite(Number(sessionBrowserW)) && Number(sessionBrowserW) > 0
      ? Math.round(HX.clamp(Number(sessionBrowserW), minW, maxW))
      : minW;
    app.style.setProperty('--browser-w', targetW + 'px');
  }
  function popBounds() {
    const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1.5;
    const popMin = Math.round(Math.max(240, 220 * Math.min(1.25, Math.max(0.85, sc))));
    const popMax = Math.round(Math.max(popMin + 80, 560 * Math.min(1.2, Math.max(1, sc))));
    return { popMin, popMax };
  }
  function popWidth() {
    const { popMin, popMax } = popBounds();
    const target = popDragW != null ? popDragW : (sessionPopW != null ? sessionPopW : popMin);
    return HX.clamp(target, popMin, popMax);
  }
  function placePopout() {
    if (!pop || !popOpen) return;
    const col = HX.$('#sidecol') || root;
    if (!col || !col.getBoundingClientRect) return;
    const r = col.getBoundingClientRect();
    const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
    const { popMin } = popBounds();
    const room = Math.max(popMin, vw - r.right - 240);      /* the lanes keep at least 240 px */
    const availMax = Math.max(180, vw - r.right - 12);
    pop.style.left = Math.round(r.right) + 'px';
    pop.style.top = Math.round(r.top) + 'px';
    pop.style.height = Math.round(r.height) + 'px';
    pop.style.width = Math.round(Math.min(popWidth(), room, availMax)) + 'px';
  }
  function popTitleFor(id) {
    if (similarState) return 'Similar to ' + similarState.targetName;
    if (query) return 'Search';
    if (id === 'extproj') return 'External Projects';
    if (String(id).startsWith('col:')) {
      const col = COLLECTIONS.find((c) => 'col:' + c.id === id);
      return col ? (col.name + ' Collection') : id;
    }
    const c = HX.BROWSER.cats.concat(HX.BROWSER.places).find((c) => c.id === id);
    return placeName(id) || (c ? c.name : id);
  }
  function openPopout() {
    if (!pop) return;
    popOpen = true; pop.hidden = false;
    popTitle.textContent = popTitleFor(cat);
    placePopout();
  }
  function friendlyBrowserError(raw) {
    const s = String(raw || '').trim();
    if (!s || /^(undefined|null|nan)$/i.test(s) || /traceback|file\s+"|http\s+5\d\d|internal server error/i.test(s)) {
      return 'Could not read your sound folders right now. Check that HypnoMix is running and try again.';
    }
    if (/failed to fetch|networkerror|load failed|econnrefused/i.test(s)) {
      return 'Could not reach HypnoDAW. Make sure it is running and try again.';
    }
    return s;
  }
  function focusableRows() {
    if (!list || !list.querySelectorAll) return [];
    return Array.from(list.querySelectorAll('.br-item[tabindex="0"]'));
  }
  function focusItemRow(row) {
    if (!row) return;
    if (typeof row.focus === 'function') row.focus();
    if (typeof row.scrollIntoView === 'function') { try { row.scrollIntoView({ block: 'nearest' }); } catch (_) {} }
  }
  function moveItemFocus(curRow, mode) {
    const rows = focusableRows();
    if (!rows.length) return false;
    let nextIdx = 0;
    if (mode === 'first') nextIdx = 0;
    else if (mode === 'last') nextIdx = rows.length - 1;
    else {
      const i = rows.indexOf(curRow);
      nextIdx = i < 0 ? 0 : HX.clamp(i + mode, 0, rows.length - 1);
    }
    focusItemRow(rows[nextIdx]);
    return true;
  }
  function closePopout(restoreFocus) {
    if (!pop || !popOpen) return;
    const wasInside = !!(typeof document !== 'undefined' && document.activeElement && pop.contains && pop.contains(document.activeElement));
    popOpen = false; pop.hidden = true;
    if (previewing) stopPreview();
    HX.$$('.br-cat.open', root).forEach((r) => r.classList.remove('open'));
    if ((restoreFocus || wasInside) && root) {
      const target = query && HX.browserSearch
        ? HX.browserSearch
        : (cats && cats.querySelector && cats.querySelector('[data-cat="' + (window.CSS && CSS.escape ? CSS.escape(cat) : cat) + '"]')) || HX.browserSearch;
      if (target && typeof target.focus === 'function') { try { target.focus(); } catch (_) {} }
    }
  }
  HX.browserPopout = { open: () => openPopout(), close: closePopout, isOpen: () => popOpen };
  document.addEventListener('pointerdown', (e) => {
    if (!popOpen || !pop) return;
    if (root && root.contains(e.target)) return;      /* the pop-out is the Browser's child */
    if (e.target.closest && e.target.closest('.hx-menu, .ctx, [role="menu"]')) return;
    closePopout();
  });
  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;   /* a dialog's Esc is its own */
    const a = typeof document !== 'undefined' ? document.activeElement : null;
    const isTyping = !!(a && (/INPUT|TEXTAREA|SELECT/.test(a.tagName || '') || a.isContentEditable));
    if (e.key === 'Escape') {
      if (hotSwapState.active) { e.preventDefault(); HX.hotSwap.exit(); return; }
      if (!popOpen) return;
      if (document.activeElement === HX.browserSearch && query) return;      /* Esc in Search clears it first */
      closePopout(true);
      return;
    }
    if (!isTyping && !e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey && (e.key === 'q' || e.key === 'Q')) {
      e.preventDefault();
      HX.hotSwap.toggle();
    }
  });
  if (window.addEventListener) {
    window.addEventListener('resize', () => { syncSidebarWidth(); placePopout(); });
  }
  if (HX.on) {
    HX.on('scale', () => {
      const run = () => { syncSidebarWidth(); placePopout(); };
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run);
      else run();
    });
  }

  /* Live-style type of a row, for sorting and the headers in the pop-out */
  const TYPE_RULES = [
    [/de-?ess|compress|comp\b|limit|expander|gate|dynamic|transient|glue|leveler|sidechain/i, 'Dynamics'],
    [/\beq\b|equali|filter|pass\b|high\/low|tilt|graphic/i, 'EQ & Filters'],
    [/reverb|hall|room|plate|delay|echo|verb/i, 'Delay & Reverb'],
    [/chorus|flang|phas|tremolo|wobble|vibrato|ensemble|rotary|pan\b|width|stereo/i, 'Modulation'],
    [/saturat|distort|drive|tape|crush|amp\b|warm|fuzz|clip/i, 'Distortion & Saturation'],
    [/pitch|tune|align|harmon|vocal/i, 'Pitch & Vocals'],
    [/utility|gain|meter|analy|scope|tuner|scan|check|dehiss|smooth|noise/i, 'Utility & Repair'],
  ];
  const MIDI_RULES = [[/arp/i, 'Arpeggiators'], [/chord|harm/i, 'Chords'], [/scale|pitch|transpos/i, 'Pitch & Scale'], [/velocity|random|humani|groove/i, 'Feel & Velocity'], [/echo|repeat|delay/i, 'Note Echo & Repeat']];
  const INST_RULES = [[/drum|kit|808|909|perc/i, 'Drums'], [/sampl|sf2|rompler/i, 'Samplers'], [/piano|keys|organ|rhodes|wurl|clav/i, 'Keys & Pianos'], [/string|pad|choir|orchestr/i, 'Strings & Pads'], [/synth|mono|poly|bass|lead|fm|wavetable/i, 'Synths']];
  function typeOf(it, k) {
    if (it.group) return it.group;
    if (it.cat && !HX.BROWSER.items[it.cat]) return it.cat;   /* a starter item's own type (Pads, Dynamics, Swing…) */
    const n = (it.name || '') + ' ' + (it.sub || '');
    const rules = k === 'mfx' ? MIDI_RULES : k === 'inst' ? INST_RULES : (k === 'afx' || k === 'plug' || k === 'hx' || k === 'user') ? TYPE_RULES : null;
    if (!rules) return '';
    for (const [re, t] of rules) if (re.test(n)) return t;
    return 'Other';
  }
  function sortRows(arr, k) {
    const byName = (a, b) => String(a.name).localeCompare(String(b.name), undefined, { sensitivity: 'base', numeric: true });
    if (sortMode === 'name') return arr.slice().sort(byName).map((it) => Object.assign({}, it, { group: undefined, _type: '' }));
    const typed = arr.map((it) => Object.assign({}, it, { _type: typeOf(it, k) }));
    if (!typed.some((it) => it._type)) return typed.sort(byName);
    const fixed = TYPE_RULES.concat(MIDI_RULES, INST_RULES).map((r) => r[1]);
    const rank = (t) => (t === 'Other' || !t ? 1e6 : fixed.indexOf(t) >= 0 ? fixed.indexOf(t) : 1e3);
    return typed.sort((a, b) => rank(a._type) - rank(b._type) || String(a._type).localeCompare(String(b._type)) || byName(a, b));
  }

  /* the Knobs bottom strip: a full-width single row of performance knobs covering the bottom bar (no faders, just knobs);
     opened from the bottom bar (Knobs), Esc or × closes it */
  let ctlPop = null;
  HX.toggleControls = function (force) {
    const show = force != null ? !!force : !(ctlPop && !ctlPop.hidden);
    const appEl = HX.$('#app');
    if (!show) {
      if (ctlPop) ctlPop.hidden = true;
      if (appEl) appEl.classList.remove('knobs-open');
      HX.syncPanelToggles && HX.syncPanelToggles();
      HX.autoFitActiveView && HX.autoFitActiveView();
      return;
    }
    if (!ctlPop) {
      const body = h('div.ctl-body.knobs-row-body');
      const head = h('div.ctl-head', null, h('span', null, 'Knobs'), h('small', null, 'Performance rack'),
        h('button.btn', { type: 'button', onclick: () => { HX.toggleControls(false); HX.setView && HX.setView('dj'); }, 'data-info': 'Open DJ Mode, the full rack' }, 'Full DJ ↗'),
        h('button.tbtn', { type: 'button', 'aria-label': 'Close Knobs', onclick: () => HX.toggleControls(false) }, '×'));
      ctlPop = h('div.ctl-pop.knobs-dock', { role: 'dialog', 'aria-label': 'Knobs' }, head, body);
      ctlPop.hidden = true;
      document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && ctlPop && !ctlPop.hidden && !(HX.modalOpen && HX.modalOpen())) HX.toggleControls(false); });
      document.body.append(ctlPop);
    }
    renderMiniFx(ctlPop.querySelector('.ctl-body'));
    ctlPop.hidden = false;
    if (appEl) appEl.classList.add('knobs-open');
    HX.syncPanelToggles && HX.syncPanelToggles();
    HX.autoFitActiveView && HX.autoFitActiveView();
  };
  HX.controlsOpen = () => !!(ctlPop && !ctlPop.hidden);

  function renderMiniFx(box) {
    box.replaceChildren();
    const dj = HX.djState;
    if (!dj) { box.append(h('div', { style: { padding: '8px', color: 'var(--tx2)' } }, 'Knobs strip ready')); return; }
    const busLabel = { master: 'Master', drums: 'Drums', music: 'Music', vocals: 'Vocals' }[dj.bus] || 'Master';
    const ccOf = (id) => {
      for (const [k, v] of Object.entries(dj.midiMap || {})) if (v === id) return 'CC' + k.split(':')[1];
      return null;
    };
    const MINI_KNOBS = [
      { id: 'filter_pos',   label: 'DJ Filter',  min: -1,  max: 1,    def: 0,    step: 0.01, bi: true,  fmt: v => Math.abs(v) < 0.015 ? 'Flat' : (v < 0 ? `LP ${Math.round(-v * 100)}%` : `HP ${Math.round(v * 100)}%`) },
      { id: 'filter_res',   label: 'Resonance',  min: 0,   max: 0.85, def: 0.25, step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'filter_drift', label: 'LFO Drift',  min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'washout',      label: 'Washout',    min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'reverb_mix',   label: 'Reverb Mix', min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'reverb_size',  label: 'Rev Size',   min: 0.1, max: 1,    def: 0.7,  step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'delay_mix',    label: 'Delay Mix',  min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'delay_fb',     label: 'Delay FB',   min: 0,   max: 0.85, def: 0.45, step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'phaser_mix',   label: 'Phaser',     min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'width_mod',    label: 'Width',      min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'pump_depth',   label: 'Pump 1/4',   min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'saturation',   label: 'Saturation', min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'distortion',   label: 'Distortion', min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'warmth',       label: 'Warmth',     min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'mix',          label: 'Dry/Wet',    min: 0,   max: 1,    def: 1.0,  step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
      { id: 'trance',       label: 'Trance',     min: 0,   max: 1,    def: 0,    step: 0.01, bi: false, fmt: v => `${Math.round(v * 100)}%` },
    ];
    const MINI_FADERS = [];

    const svgNS = 'http://www.w3.org/2000/svg';
    const polar = (cx, cy, r, deg) => {
      const rad = (deg - 90) * Math.PI / 180;
      return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
    };
    const arcPath = (cx, cy, r, a0, a1) => {
      if (Math.abs(a1 - a0) < 0.5) return '';
      const s = a0 < a1 ? a0 : a1, e = a0 < a1 ? a1 : a0;
      const [x0, y0] = polar(cx, cy, r, s), [x1, y1] = polar(cx, cy, r, e);
      const large = (e - s) > 180 ? 1 : 0;
      return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${r} ${r} 0 ${large} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
    };

    const grid = h('div.br-fx-grid');
    MINI_KNOBS.forEach((k, idx) => {
      const valEl = h('span.dj-knob-val', null, k.fmt(dj[k.id] || 0));
      const cc = ccOf(k.id);
      const gid = 'fxPrismG' + idx;
      const mkSvg = (tag, attrs) => {
        const el = document.createElementNS ? document.createElementNS(svgNS, tag) : document.createElement(tag);
        if (attrs) Object.keys(attrs).forEach((ak) => el.setAttribute(ak, attrs[ak]));
        return el;
      };
      const svg = mkSvg('svg', { viewBox: '0 0 80 80', class: 'fx-knob-svg', 'aria-hidden': 'true' });
      const defs = mkSvg('defs');
      const grad = mkSvg('linearGradient', { id: gid, x1: '0%', y1: '0%', x2: '100%', y2: '100%' });
      [['0%', '#b098f0'], ['25%', '#d9967a'], ['50%', '#c8b37c'], ['75%', '#93b39a'], ['100%', '#8eaab8']].forEach(([off, col]) => {
        grad.appendChild(mkSvg('stop', { offset: off, 'stop-color': col }));
      });
      defs.appendChild(grad);
      svg.appendChild(defs);
      for (let i = 0; i <= 10; i++) {
        const a = -135 + i * 27;
        const [x0, y0] = polar(40, 40, 35.5, a), [x1, y1] = polar(40, 40, i % 5 === 0 ? 39 : 37.8, a);
        svg.appendChild(mkSvg('line', {
          x1: x0.toFixed(1), y1: y0.toFixed(1), x2: x1.toFixed(1), y2: y1.toFixed(1),
          class: 'fx-tick' + (i % 5 === 0 ? ' maj' : ''),
        }));
      }
      svg.appendChild(mkSvg('path', { class: 'fx-arc-bg', d: arcPath(40, 40, 31, -135, 135) }));
      const fgPath = mkSvg('path', { class: 'fx-arc-fg', stroke: 'url(#' + gid + ')', d: '' });
      svg.appendChild(fgPath);
      const cap = h('div.fx-cap', null, h('div.fx-cap-inner', null, h('span.fx-needle')));
      const dial = h('div.fx-knob', {
        role: 'slider', tabindex: '0',
        'aria-label': `${busLabel} ${k.label}`,
        'aria-valuemin': String(k.min), 'aria-valuemax': String(k.max),
        'data-info': `${busLabel} · ${k.label} · drag up/down, Shift = fine, click = edit device, double-click = reset`,
        style: { '--prism-delay': (-idx * 1.4) + 's' },
      }, svg, cap);

      const applyVal = (raw, notify) => {
        const v = HX.clamp(Math.round(raw / k.step) * k.step, k.min, k.max);
        const clean = Math.abs(v) < 1e-6 ? 0 : Math.round(v * 1000) / 1000;
        dj[k.id] = clean;
        const norm = (clean - k.min) / (k.max - k.min);
        const deg = -135 + norm * 270;
        if (cap.style && cap.style.setProperty) cap.style.setProperty('--deg', deg.toFixed(1) + 'deg');
        const active = k.bi ? Math.abs(clean) >= 0.015 : norm > 0.005;
        dial.classList.toggle('active', active);
        if (fgPath) fgPath.setAttribute('d', k.bi ? arcPath(40, 40, 31, 0, deg) : arcPath(40, 40, 31, -135, deg));
        valEl.textContent = k.fmt(clean);
        dial.setAttribute('aria-valuenow', String(clean));
        dial.setAttribute('aria-valuetext', k.fmt(clean));
        if (notify) {
          if (HX.djPushState) HX.djPushState();
          if (HX.renderDj) HX.renderDj();
        }
      };
      applyVal(dj[k.id] || 0, false);

      let clickTimer = null;
      dial.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        dial.focus();
        dial.classList.add('dragging');
        const y0 = e.clientY, x0 = e.clientX, v0 = dj[k.id] || 0, span = k.max - k.min;
        let moved = false;
        const mv = (ev) => {
          if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) >= 4) moved = true;
          if (!moved) return;
          const sens = ev.shiftKey ? 0.0018 : 0.0065;
          applyVal(v0 + (y0 - ev.clientY) * sens * span, true);
        };
        const up = () => {
          dial.classList.remove('dragging');
          window.removeEventListener('pointermove', mv);
          window.removeEventListener('pointerup', up);
          if (!moved && HX.openDeviceForDjControl) {
            clearTimeout(clickTimer);
            clickTimer = setTimeout(() => { clickTimer = null; HX.openDeviceForDjControl(k.id); }, 210);
          }
        };
        window.addEventListener('pointermove', mv);
        window.addEventListener('pointerup', up);
      });
      dial.addEventListener('dblclick', (e) => {
        e.stopPropagation();
        if (clickTimer) { clearTimeout(clickTimer); clickTimer = null; }
        applyVal(k.def, true);
      });
      dial.addEventListener('wheel', (e) => {
        e.preventDefault(); e.stopPropagation();
        const dir = e.deltaY < 0 ? 1 : -1;
        applyVal((dj[k.id] || 0) + dir * (e.shiftKey ? 0.01 : 0.04) * (k.max - k.min), true);
      }, { passive: false });
      dial.addEventListener('keydown', (e) => {
        const step = (e.shiftKey ? 0.01 : 0.05) * (k.max - k.min);
        if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); applyVal((dj[k.id] || 0) + step, true); }
        else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); applyVal((dj[k.id] || 0) - step, true); }
        else if (e.key === 'Home') { e.preventDefault(); applyVal(k.min, true); }
        else if (e.key === 'End') { e.preventDefault(); applyVal(k.max, true); }
      });

      grid.append(h('div.br-fx-card', { style: { '--prism-delay': (-idx * 1.4) + 's' } },
        h('div.fx-card-top', null, h('span.fx-card-lbl', null, k.label), cc ? h('span.dj-cc', null, cc) : null),
        dial,
        valEl));
    });

    const faders = h('div.br-fx-faders');
    MINI_FADERS.forEach((f, idx) => {
      const valEl = h('span.dj-knob-val', null, f.fmt(dj[f.id] || 0));
      const cc = ccOf(f.id);
      const fill = h('div.fx-fader-fill');
      const thumb = h('div.fx-fader-cap');
      const track = h('div.fx-fader-track', {
        role: 'slider', tabindex: '0',
        'aria-label': `${f.target} Level`,
        'aria-valuemin': String(f.min), 'aria-valuemax': String(f.max),
        'data-info': `${f.target} · Level · drag, click track, Shift = fine, double-click = default`,
        style: { '--prism-delay': (-idx * 2.2) + 's' },
      }, h('div.fx-fader-ticks', { 'aria-hidden': 'true' }), fill, thumb);

      const applyFader = (raw, notify) => {
        const v = HX.clamp(Math.round(raw / f.step) * f.step, f.min, f.max);
        const clean = Math.round(v * 1000) / 1000;
        dj[f.id] = clean;
        const pct = ((clean - f.min) / (f.max - f.min)) * 100;
        fill.style.height = pct.toFixed(1) + '%';
        thumb.style.bottom = `calc(${pct.toFixed(1)}% - 9px)`;
        track.classList.toggle('active', pct > 0.5);
        valEl.textContent = f.fmt(clean);
        track.setAttribute('aria-valuenow', String(clean));
        track.setAttribute('aria-valuetext', f.fmt(clean));
        if (notify) {
          if (HX.djPushState) HX.djPushState();
          if (HX.renderDj) HX.renderDj();
        }
      };
      applyFader(dj[f.id] || 0, false);

      track.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        track.focus();
        track.classList.add('dragging');
        const setFromY = (cy) => {
          const r = track.getBoundingClientRect();
          const norm = HX.clamp((r.bottom - cy) / Math.max(1, r.height), 0, 1);
          applyFader(f.min + norm * (f.max - f.min), true);
        };
        if (!e.target.closest('.fx-fader-cap')) setFromY(e.clientY);
        const y0 = e.clientY, v0 = dj[f.id] || 0;
        const mv = (ev) => {
          if (ev.shiftKey) {
            applyFader(v0 + (y0 - ev.clientY) * 0.002 * (f.max - f.min), true);
          } else {
            setFromY(ev.clientY);
          }
        };
        const up = () => {
          track.classList.remove('dragging');
          window.removeEventListener('pointermove', mv);
          window.removeEventListener('pointerup', up);
        };
        window.addEventListener('pointermove', mv);
        window.addEventListener('pointerup', up);
      });
      track.addEventListener('dblclick', (e) => { e.stopPropagation(); applyFader(f.def, true); });
      track.addEventListener('wheel', (e) => {
        e.preventDefault(); e.stopPropagation();
        const dir = e.deltaY < 0 ? 1 : -1;
        applyFader((dj[f.id] || 0) + dir * (e.shiftKey ? 0.01 : 0.04) * (f.max - f.min), true);
      }, { passive: false });
      track.addEventListener('keydown', (e) => {
        const step = (e.shiftKey ? 0.01 : 0.05) * (f.max - f.min);
        if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); applyFader((dj[f.id] || 0) + step, true); }
        else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); applyFader((dj[f.id] || 0) - step, true); }
        else if (e.key === 'Home') { e.preventDefault(); applyFader(f.min, true); }
        else if (e.key === 'End') { e.preventDefault(); applyFader(f.max, true); }
      });

      faders.append(h('div.br-fx-fader', { style: { '--prism-delay': (-idx * 2.2) + 's' } },
        h('span.dj-fader-lbl', { title: f.target }, f.label),
        cc ? h('span.dj-cc', null, cc) : null,
        track,
        valEl));
    });

    box.append(grid);
  }

  HX.mountBrowser = function () {
    root = HX.$('#browser');
    root.innerHTML = '';
    const app = HX.$('#app');
    if (app && app.classList) app.classList.remove('browser-full-h');
    syncSidebarWidth();

    let searchPushT = null;
    const search = h('input', {
      placeholder: 'Search  ⌘F',
      'data-info': 'Multi-word AND search (e.g. "kick 808") · ⌘F or / · ArrowDown jumps to results · Esc clears',
      oninput: (e) => {
        query = e.target.value.toLowerCase();
        similarState = null;
        rowLimit = ROWS_MAX;
        renderItems();
        if (query) openPopout();
        else popTitle.textContent = popTitleFor(cat);
        clearTimeout(searchPushT);
        searchPushT = setTimeout(() => pushNavState(cat, query), 350);
      },
    });
    search.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { search.value = ''; query = ''; similarState = null; rowLimit = ROWS_MAX; renderItems(); search.blur(); return; }
      if (e.key === 'ArrowDown') {
        if (!popOpen) openPopout();
        if (moveItemFocus(null, 'first')) { e.preventDefault(); e.stopPropagation(); }
      }
    });
    HX.browserSearch = search;
    navBackBtn = h('button.tbtn.br-nav-btn#btnBrowserBack', {
      type: 'button', disabled: true, 'aria-label': 'Previous browser search or folder', title: 'Back',
      onclick: () => HX.browserHistory.back(),
    }, '◀');
    navFwdBtn = h('button.tbtn.br-nav-btn#btnBrowserFwd', {
      type: 'button', disabled: true, 'aria-label': 'Next browser search or folder', title: 'Forward',
      onclick: () => HX.browserHistory.forward(),
    }, '▶');
    const hotSwapBtn = h('button.tbtn.br-hotswap-btn#btnHotSwap', {
      type: 'button', 'aria-pressed': 'false', 'aria-label': 'Toggle Hot-Swap Mode (Q)',
      title: 'Hot-Swap Mode (Q) — audition replacement sounds/devices in-place',
      'data-info': 'Hot-Swap Mode (Q) · audition replacement samples, presets, or devices in-place while transport plays',
      onclick: () => HX.hotSwap.toggle(),
    }, 'Q');
    let tempBottomDockedForFullH = false;
    const fullHBtn = h('button.tbtn.br-fullh-btn#btnBrowserFullH', {
      type: 'button',
      'aria-pressed': 'false',
      'aria-label': 'Expand Browser full height',
      'data-info': 'Expand Browser all the way to the bottom',
      onclick: () => HX.toggleBrowserFullHeight && HX.toggleBrowserFullHeight(),
    }, '⤓');
    HX.toggleBrowserFullHeight = function (force) {
      const appEl = HX.$('#app');
      if (!appEl || !appEl.classList) return false;
      const next = typeof force === 'boolean' ? force : !appEl.classList.contains('browser-full-h');
      appEl.classList.toggle('browser-full-h', next);
      if (next) {
        if (!appEl.classList.contains('as-bottom-dock') && !appEl.classList.contains('as-floating') && !appEl.classList.contains('dock-min') && HX.toggleAssistantBottomDock) {
          tempBottomDockedForFullH = true;
          HX.toggleAssistantBottomDock(true, true);
        }
      } else if (tempBottomDockedForFullH) {
        tempBottomDockedForFullH = false;
        if (appEl.classList.contains('as-bottom-dock') && HX.toggleAssistantBottomDock) {
          HX.toggleAssistantBottomDock(false, true);
        }
      }
      fullHBtn.classList.toggle('on', next);
      fullHBtn.setAttribute('aria-pressed', String(next));
      fullHBtn.textContent = next ? '⤒' : '⤓';
      fullHBtn.setAttribute('data-info', next ? 'Restore Browser above bottom bar' : 'Expand Browser all the way to the bottom');
      if (HX.arrange) HX.arrange.dirty = true;
      placePopout();
      if (HX.autoFitActiveView) HX.autoFitActiveView();
      return next;
    };
    cats = h('div.br-cats');
    list = h('div.br-items');
    list.addEventListener('keydown', (e) => {
      if (!e || (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName || ''))) return;
      if (e.key === 'ArrowDown') { if (moveItemFocus(e.target, 1)) { e.preventDefault(); e.stopPropagation(); } }
      else if (e.key === 'ArrowUp') { if (moveItemFocus(e.target, -1)) { e.preventDefault(); e.stopPropagation(); } }
      else if (e.key === 'Home') { if (moveItemFocus(e.target, 'first')) { e.preventDefault(); e.stopPropagation(); } }
      else if (e.key === 'End') { if (moveItemFocus(e.target, 'last')) { e.preventDefault(); e.stopPropagation(); } }
      else if (e.key === '/' && !e.metaKey && !e.ctrlKey && !e.altKey && HX.browserSearch) {
        e.preventDefault(); e.stopPropagation();
        HX.browserSearch.focus();
      }
    });
    if (!root._hxSlashBound) {
      root._hxSlashBound = true;
      root.addEventListener('keydown', (e) => {
        if (!e || e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return;
        if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName || '')) return;
        if (HX.browserSearch && typeof HX.browserSearch.focus === 'function') {
          e.preventDefault(); e.stopPropagation();
          HX.browserSearch.focus();
        }
      });
    }
    let autoPreviewOn = true;
    try {
      const savedAp = localStorage.getItem('hx_browser_autopreview');
      if (savedAp === '0' || savedAp === 'false') autoPreviewOn = false;
    } catch (_) {}
    HX.isBrowserAutoPreview = () => autoPreviewOn;
    HX.setBrowserAutoPreview = (on) => {
      autoPreviewOn = !!on;
      try { localStorage.setItem('hx_browser_autopreview', autoPreviewOn ? '1' : '0'); } catch (_) {}
      if (autoPrevBtn) {
        autoPrevBtn.classList.toggle('on', autoPreviewOn);
        autoPrevBtn.setAttribute('aria-pressed', String(autoPreviewOn));
      }
      if (!autoPreviewOn && previewing) stopPreview();
    };
    const autoPrevBtn = h('button.btn.ghost.br-autoprev-btn#btnBrowserAutoPreview' + (autoPreviewOn ? '.on' : ''), {
      type: 'button',
      'aria-pressed': String(autoPreviewOn),
      'aria-label': 'Auto-Preview sounds on click or arrow key',
      title: 'Headphone Auto-Preview: automatically audition sounds when clicked or navigated with arrow keys',
      onclick: () => HX.setBrowserAutoPreview(!autoPreviewOn),
    }, '🎧');
    prevBtn = h('button.br-prev-btn', {
      type: 'button', disabled: true, 'aria-label': 'Preview the selected sound',
      onclick: () => {
        if (previewing) stopPreview();
        else playPreview(selected());
      },
    }, '▶');
    prevName = h('span.br-prev-name', null, 'No sound selected');
    prevMeta = h('small.br-prev-meta');
    warpToggleBtn = h('button.btn.ghost.br-warp-btn#btnBrowserPreviewWarp', {
      type: 'button',
      'aria-pressed': String(previewWarped),
      'aria-label': 'Toggle Warped or Raw tempo-synced preview',
      title: 'Warped: tempo-sync loops to session BPM · Raw: original tempo',
      'data-info': 'Tempo-synced preview: Warped matches session BPM during playback, Raw plays original speed',
      onclick: () => {
        HX.setBrowserPreviewWarped(!previewWarped);
        if (previewing) { const cur = previewing; stopPreview(); playPreview(cur); }
      },
    }, previewWarped ? 'Warped' : 'Raw');
    warpToggleBtn.classList.toggle('on', previewWarped);
    const prevWrap = h('div.br-preview', { 'data-info': 'Tempo-synced preview of the selected sound · 🎧 auto-auditions on select · Warped matches session BPM' }, autoPrevBtn, prevBtn, prevName, prevMeta, warpToggleBtn);

    tagBarEl = h('div.br-tag-bar', { role: 'toolbar', 'aria-label': 'Tag filters' });
    hotSwapBarEl = h('div.br-hotswap-bar', { hidden: true, role: 'status' },
      h('span.br-hs-label', null, 'Hot-Swap Active'),
      h('button.btn.ghost', { type: 'button', onclick: () => HX.hotSwap.exit() }, 'Done (Esc)'));

    /* the pop-out (built once, shown beside the column) */
    popTitle = h('span.br-pop-title');
    popCount = h('small.br-pop-count');
    const sortSel = h('select.br-pop-sort', { 'aria-label': 'Sort', 'data-info': 'Sort the items: by type (grouped, as Live does) or A to Z',
      onchange: (e) => { sortMode = e.target.value; HX.prefs && HX.prefs.set('browserSort', sortMode); renderItems(); } },
      h('option', { value: 'type' }, 'By type'), h('option', { value: 'name' }, 'A–Z'));
    sortMode = (HX.prefs && HX.prefs.get('browserSort', 'type')) === 'name' ? 'name' : 'type';
    sortSel.value = sortMode;
    sessionPopW = null;
    sessionBrowserW = null;
    const popResize = h('div.br-pop-resize', { title: 'Drag to resize · double-click: minimum width', role: 'separator', 'aria-orientation': 'vertical' });
    popResize.ondblclick = () => { popDragW = null; sessionPopW = null; HX.prefs && HX.prefs.set('browserPopW', null); placePopout(); };
    popResize.onpointerdown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      popResize.classList.add('dragging');
      const x0 = e.clientX, w0 = pop.getBoundingClientRect().width;
      const colEl = HX.$('#sidecol') || root;
      let latestW = Math.round(w0);
      const mv = (ev) => {
        const { popMin, popMax } = popBounds();
        const r = colEl && colEl.getBoundingClientRect ? colEl.getBoundingClientRect() : { right: 300 };
        const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
        const room = Math.max(popMin, vw - r.right - 240);
        const maxAllowed = Math.min(popMax, room, Math.max(180, vw - r.right - 12));
        latestW = Math.round(HX.clamp(w0 + ev.clientX - x0, popMin, Math.max(popMin, maxAllowed)));
        popDragW = latestW;
        placePopout();
      };
      const end = () => {
        popResize.classList.remove('dragging');
        window.removeEventListener('pointermove', mv);
        window.removeEventListener('pointerup', end);
        window.removeEventListener('pointercancel', end);
        popDragW = null;
        sessionPopW = latestW;
        placePopout();
      };
      window.addEventListener('pointermove', mv);
      window.addEventListener('pointerup', end);
      window.addEventListener('pointercancel', end);
    };
    if (pop) pop.remove();
    pop = h('div.br-popout', { role: 'region', 'aria-label': 'Browser items' },
      h('div.br-popout-head', null, popTitle, popCount, sortSel,
        h('button.tbtn.br-pop-x', { type: 'button', 'aria-label': 'Close', 'data-info': 'Close · Esc', onclick: closePopout }, '×')),
      hotSwapBarEl, tagBarEl, list, prevWrap, popResize);
    pop.hidden = true;   /* position: fixed, so it sits beside the column though it is the Browser's own child */

    /* the column's right edge: its width (Library and AI Chat together), scale- and viewport-aware */
    const col = HX.$('#sidecol') || root;
    HX.$$('.br-resize', col).forEach((r) => r.remove());
    const resizer = h('div.br-resize', { title: 'Drag to resize the column · double-click: minimum width', role: 'separator', 'aria-orientation': 'vertical' });
    const collapsePill = h('button.split-pill.split-pill-v', {
      type: 'button',
      'aria-label': 'Collapse or expand Browser',
      title: 'Collapse Browser',
      onpointerdown: (e) => { e.stopPropagation(); },
      ondblclick: (e) => { e.stopPropagation(); },
      onclick: (e) => { e.stopPropagation(); HX.toggleBrowser && HX.toggleBrowser(); },
    }, '‹');
    resizer.append(collapsePill);
    resizer.ondblclick = () => {
      sessionBrowserW = null;
      if (app.dataset) delete app.dataset.brAutoClamp;
      HX.prefs && HX.prefs.set('browserW', null);
      syncSidebarWidth();
      HX.arrange.dirty = true;
      placePopout();
      if (HX.reflowToolbars) HX.reflowToolbars();
    };
    resizer.onpointerdown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      resizer.classList.add('dragging');
      const startX = e.clientX;
      const startW = col.getBoundingClientRect().width;
      const move = (ev) => {
        const { minW, maxW } = sidebarBounds();
        const w = Math.round(HX.clamp(startW + (ev.clientX - startX), minW, maxW));
        sessionBrowserW = w;
        if (app.dataset) delete app.dataset.brAutoClamp;
        app.style.setProperty('--browser-w', w + 'px');
        HX.arrange.dirty = true;
        placePopout();
        if (HX.reflowToolbars) HX.reflowToolbars();
      };
      const end = () => {
        resizer.classList.remove('dragging');
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', end);
        window.removeEventListener('pointercancel', end);
        const { minW, maxW } = sidebarBounds();
        const wNow = Math.round(HX.clamp(col.getBoundingClientRect().width, minW, maxW));
        sessionBrowserW = wNow;
        app.style.setProperty('--browser-w', wNow + 'px');
        HX.arrange.dirty = true;
        placePopout();
        if (HX.reflowToolbars) HX.reflowToolbars();
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', end);
      window.addEventListener('pointercancel', end);
    };

    const scanFooter = h('div.br-footer', null, h('button.br-cat.br-scan-daws#btnScanDawProjects', {
      type: 'button', onclick: () => askScanDawProjects(),
      'data-info': 'Scan your computer for external DAW projects (.als, .logicx, .band, .ptx, .rpp, .dawproject, .flp, .bwproject, .song, .cpr, .aaf) to bring into External Projects and import into HypnoDAW',
    }, svg('other'), 'Scan DAW Projects…'));
    root.append(h('div.br-search', null, navBackBtn, navFwdBtn, search, hotSwapBtn), cats, scanFooter, pop);
    if (search.parentNode) search.parentNode.append(fullHBtn);
    col.append(resizer);
    if (sidecolRo) { sidecolRo.disconnect(); sidecolRo = null; }
    if (typeof ResizeObserver === 'function' && col) {
      sidecolRo = new ResizeObserver(() => placePopout());
      sidecolRo.observe(col);
    }
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(syncSidebarWidth);
    else syncSidebarWidth();
    renderCats(); renderTagBar(); renderItems(); updatePreviewUI();
    pushNavState(cat, query);
    SN.load();
    loadTagsFromServer();
    loadExternalProjects();
    refreshPlugins();
  };

  const SMART_FACETS = [
    { id: 'loop', label: 'Loops' },
    { id: 'hit', label: 'One-Shots' },
    { id: 'wav', label: 'WAV' },
    { id: 'midi', label: 'MIDI' },
    { id: 'synth', label: 'Synths' },
    { id: 'fx', label: 'FX' },
  ];
  const SAVED_VIEWS_KEY = 'hx_browser_saved_views';
  let savedViews = [];
  try {
    const rawSv = JSON.parse(localStorage.getItem(SAVED_VIEWS_KEY) || '[]');
    if (Array.isArray(rawSv)) savedViews = rawSv.filter((v) => v && v.name);
  } catch (_) {}
  function persistSavedViews() {
    try { localStorage.setItem(SAVED_VIEWS_KEY, JSON.stringify(savedViews.slice(0, 16))); } catch (_) {}
  }

  function renderTagBar() {
    if (!tagBarEl) return;
    if (tagBarEl.replaceChildren) tagBarEl.replaceChildren();
    else tagBarEl.innerHTML = '';
    SMART_FACETS.forEach((f) => {
      const on = activeFilterTags.has(f.id);
      tagBarEl.append(h('button.br-tag-chip.br-facet' + (on ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(on),
        'data-facet': f.id,
        onclick: () => BT.toggleFilterTag(f.id),
      }, f.label));
    });
    const tags = tagState.custom_tags || [];
    tags.forEach((tg) => {
      const on = activeFilterTags.has(tg);
      tagBarEl.append(h('button.br-tag-chip' + (on ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(on),
        onclick: () => BT.toggleFilterTag(tg),
      }, tg));
    });
    savedViews.forEach((sv, si) => {
      const isCur = sv.cat === cat && (sv.query || '') === (query || '');
      const chip = h('button.br-tag-chip.br-saved-view' + (isCur ? '.on' : ''), {
        type: 'button',
        title: 'Saved View: ' + sv.name + ' (right-click to remove)',
        onclick: () => {
          cat = sv.cat || cat;
          query = sv.query || '';
          if (HX.browserSearch) HX.browserSearch.value = query;
          activeFilterTags.clear();
          (sv.tags || []).forEach((t) => activeFilterTags.add(t));
          renderCats(); renderTagBar(); renderItems(); updatePreviewUI();
          openPopout();
        },
      }, '★ ' + sv.name);
      chip.addEventListener('contextmenu', (ev) => {
        ev.preventDefault();
        savedViews.splice(si, 1);
        persistSavedViews();
        renderTagBar();
      });
      tagBarEl.append(chip);
    });
    if (query || activeFilterTags.size) {
      tagBarEl.append(h('button.br-tag-chip.br-save-view', {
        type: 'button',
        title: 'Save current search & filter tags as a reusable Browser view',
        onclick: async () => {
          const defName = (query || Array.from(activeFilterTags).join(' + ') || cat).slice(0, 24);
          const name = typeof HX.promptDialog === 'function'
            ? await HX.promptDialog({ title: 'Save Browser View', label: 'View name:', value: defName, confirmLabel: 'Save' })
            : (typeof prompt === 'function' ? prompt('Save Browser View as:', defName) : defName);
          if (!name || !name.trim()) return;
          savedViews.push({ name: name.trim(), cat, query: query || '', tags: Array.from(activeFilterTags) });
          persistSavedViews();
          renderTagBar();
          HX.toast && HX.toast('Saved Browser view: ' + name.trim());
        },
      }, '+ Save View'));
    }
    if (activeFilterTags.size) {
      tagBarEl.append(h('button.br-tag-chip.clear', {
        type: 'button',
        onclick: () => BT.clearFilterTags(),
      }, 'Clear tags'));
    }
  }

  function pick(id, anchorEl) {
    if (popOpen && cat === id && !query && !similarState && anchorEl) { closePopout(); return; }     /* the open folder again: close it */
    cat = id; selItem = null; similarState = null; rowLimit = ROWS_MAX;
    if (query && HX.browserSearch) { HX.browserSearch.value = ''; query = ''; }
    pushNavState(cat, query);
    renderCats(); renderTagBar(); renderItems(); updatePreviewUI();
    if (SOUND_CATS.includes(id) || placeKey(id)) SN.load();
    if (id === 'extproj') loadExternalProjects();
    openPopout();
    const row = cats && cats.querySelector('[data-cat="' + (window.CSS && CSS.escape ? CSS.escape(id) : id) + '"]');
    if (row) row.classList.add('open');
  }
  const keyPick = (id) => (e) => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); pick(id); } };
  function renderCats() {
    cats.innerHTML = '';
    const emu = (HX.emulator && typeof HX.emulator.get === 'function')
      ? HX.emulator.get()
      : (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.emulator) || 'default';

    const customRow = (iconId, label, targetCat, info) => h('div.br-cat' + (cat === targetCat ? '.on' : '') + (popOpen && cat === targetCat ? '.open' : ''), {
      'data-cat': targetCat, tabIndex: 0, role: 'button',
      onclick: (e) => pick(targetCat, e.currentTarget), onkeydown: keyPick(targetCat),
      'data-info': info || label,
    }, svg(iconId), label);

    if (emu === 'gb') {
      cats.append(h('div.br-group.label', null, 'Library'));
      [
        ['sounds', 'Voice', 'sounds'],
        ['sounds', 'Acoustic Guitar', 'sounds'],
        ['sounds', 'Electric Guitar & Bass', 'sounds'],
        ['drums', 'Drum Kit', 'drums'],
        ['drums', 'Electronic Drum Kit', 'drums'],
        ['inst', 'Synthesizer', 'inst'],
        ['inst', 'Keyboards & Piano', 'inst'],
        ['afx', 'Audio Effects', 'afx'],
        ['samp', 'Loops', 'samp'],
        ['plug', 'Plug-ins', 'plug'],
      ].forEach(([ic, lbl, cid]) => {
        if (cid === 'plug' && !pluginsFeatureEnabled()) return;
        cats.append(customRow(ic, lbl, cid, lbl + ' · Sound Library'));
      });
      return;
    }

    if (emu === 'logic') {
      cats.append(h('div.br-group.label', null, 'Patch Library'));
      [
        ['inst', 'Bass', 'inst'],
        ['drums', 'Drum Kit', 'drums'],
        ['drums', 'Electronic Drum Kit', 'drums'],
        ['sounds', 'Guitar', 'sounds'],
        ['inst', 'Keyboard', 'inst'],
        ['inst', 'Synthesizer', 'inst'],
        ['sounds', 'Voice', 'sounds'],
        ['afx', 'Audio FX', 'afx'],
        ['mfx', 'MIDI FX', 'mfx'],
        ['plug', 'Plug-ins', 'plug'],
        ['samp', 'Loops', 'samp'],
        ['proj', 'Project Audio', 'proj'],
      ].forEach(([ic, lbl, cid]) => {
        if (cid === 'plug' && !pluginsFeatureEnabled()) return;
        cats.append(customRow(ic, lbl, cid, lbl + ' · Logic Library'));
      });
      return;
    }

    if (emu === 'fl') {
      cats.append(h('div.br-group.label', null, 'All · Browser'));
      [
        ['proj', 'Current project', 'proj'],
        ['snaps', 'Recent files', 'snaps'],
        ['plug', 'Plugin database', 'plug'],
        ['afx', 'Plugin presets', 'afx'],
        ['inst', 'Channel presets', 'inst'],
        ['afx', 'Mixer presets', 'tools'],
        ['drums', 'Packs', 'drums'],
        ['samp', 'Samples', 'samp'],
        ['clips', 'Scores', 'clips'],
        ['mfx', 'MIDI', 'mfx'],
        ['user', 'User library', 'user'],
      ].forEach(([ic, lbl, cid]) => {
        if (cid === 'plug' && !pluginsFeatureEnabled()) return;
        cats.append(customRow(ic, lbl, cid, lbl + ' · FL Browser'));
      });
      return;
    }

    if (emu === 'reaper') {
      cats.append(h('div.br-group.label', null, 'Media Explorer'));
      [
        ['proj', 'Project Directory', 'proj'],
        ['plug', 'FX & Plug-ins', 'plug'],
        ['afx', 'Audio Effects', 'afx'],
        ['inst', 'Instruments', 'inst'],
        ['samp', 'Samples & Loops', 'samp'],
        ['user', 'User Library', 'user'],
        ['extproj', 'External Projects', 'extproj'],
      ].forEach(([ic, lbl, cid]) => {
        if (cid === 'plug' && !pluginsFeatureEnabled()) return;
        cats.append(customRow(ic, lbl, cid, lbl + ' · Media Explorer'));
      });
      return;
    }

    const appendCollections = () => {
      cats.append(h('div.br-group.label', null, 'Collections'));
      COLLECTIONS.forEach((col) => {
        const cid = 'col:' + col.id;
        const cnt = (tagState.collections[col.id] || []).length;
        cats.append(h('div.br-cat.br-col-row' + (cat === cid ? '.on' : '') + (popOpen && cat === cid ? '.open' : ''), {
          'data-cat': cid, tabIndex: 0, role: 'button',
          onclick: (e) => pick(cid, e.currentTarget), onkeydown: keyPick(cid),
          'data-info': col.name + ' Collection · press key ' + col.id + ' on any Browser item to add or remove',
        }, h('i.br-col-dot', { style: { background: col.color } }), col.name, h('small', null, String(cnt))));
      });
    };
    if (emu === 'ableton') appendCollections();
    cats.append(h('div.br-group.label', null, 'Categories'));
    HX.BROWSER.cats.forEach((c) => { if (c.id !== 'plug' || pluginsFeatureEnabled()) cats.append(catRow(c)); });
    if (emu !== 'ableton') appendCollections();
    cats.append(h('div.br-group.label', null, 'Places'));
    const d = HX.api && HX.api.inApp ? SN.data : null;
    /* in the app the places are the app's own (one This Project, the User Library, added folders, Other Apps) */
    HX.BROWSER.places.filter((c) => !d || !placeKey(c.id)).forEach((c) => cats.append(catRow(c)));
    if (d) {
      d.places.forEach((p) => {
        const rm = p.removable ? h('button.br-place-rm', {
          type: 'button', 'aria-label': 'Remove ' + p.name, title: 'Remove folder from Places',
          onclick: (e) => { e.stopPropagation(); removePlace(p); },
        }, '×') : null;
        cats.append(h('div.br-cat' + (cat === p.id ? '.on' : '') + (popOpen && cat === p.id ? '.open' : ''), {
          'data-cat': p.id, tabIndex: 0, role: 'button', onclick: (e) => pick(p.id, e.currentTarget), onkeydown: keyPick(p.id),
          'data-info': p.name + (p.path ? ' · ' + p.path : '') + (p.missing ? ' · this folder is not there now' : ''),
        }, svg(p.kind === 'session' ? 'proj' : p.kind === 'library' ? 'user' : p.kind === 'other' ? 'other' : 'folder'), p.name, h('small', null, p.missing ? '?' : String((d.cats[p.id] || []).length)), rm));
      });
    }
    cats.append(h('div.br-cat' + (cat === 'extproj' ? '.on' : '') + (popOpen && cat === 'extproj' ? '.open' : ''), {
      'data-cat': 'extproj', tabIndex: 0, role: 'button',
      onclick: (e) => pick('extproj', e.currentTarget), onkeydown: keyPick('extproj'),
      'data-info': 'External Projects · ' + extProjectsDir + ' · external DAW project files (.als, .logicx, .band, .rpp, .ptx, .dawproject, .flp, .cpr, .bwproject, .song, .aaf)',
    }, svg('other'), 'External Projects', h('small', null, String(extProjects.length))));
    if (d) {
      cats.append(h('button.br-cat.br-add-place', {
        type: 'button', onclick: askAddPlace,
        'data-info': 'Add a folder of audio files to Places',
      }, svg('folder'), 'Add folder…'));
    }
    cats.append(h('button.br-cat.br-missing-btn#btnMissingFileMgr', {
      type: 'button', onclick: () => HX.openMissingFileManager(),
      'data-info': 'Missing File Manager · locate and relink offline audio files in this session',
    }, svg('folder'), 'Missing Files…'));
    /* the app's Store tab (hypnomix/app/store.js): free and open-source plug-ins, instruments, drum kits, sample packs */
    cats.append(h('div.br-cat', { onclick: () => HX.leavePage('/#store'), 'data-info': 'Store · get free plug-ins, instruments, drum kits and sample packs' }, svg('plug'), 'Store', h('small', null, '↗')));
  }
  function catRow(c) {
    const listed = HX.BROWSER.items[c.id];
    const n = c.id === 'snaps' ? S.session.snapshots.length : c.id === 'plug' ? scannedPlugins.length : (listed && listed.length ? listed.length : c.n);   /* the count of what the pop-out shows, when it is known */
    return h('div.br-cat' + (cat === c.id ? '.on' : '') + (popOpen && cat === c.id ? '.open' : ''), { 'data-cat': c.id, tabIndex: 0, role: 'button', onclick: (e) => pick(c.id, e.currentTarget), onkeydown: keyPick(c.id), 'data-info': c.name }, svg(c.id), c.name, h('small', null, String(n)));
  }

  function allLibraryItems() {
    const out = [];
    const seen = new Set();
    Object.keys(HX.BROWSER.items || {}).forEach((k) => {
      (HX.BROWSER.items[k] || []).forEach((n) => {
        const it = asItem(n);
        const key = itemKeyOf(it);
        if (!key || seen.has(key)) return;
        seen.add(key);
        out.push(Object.assign({}, it, { _cat: k }));
      });
    });
    userPresets.forEach((pr) => {
      if (!seen.has(pr.id)) {
        seen.add(pr.id);
        out.push({ id: pr.id, name: pr.name, sub: pr.ext || pr.kind, kind: 'preset', preset: pr, group: 'User Presets', _cat: 'user' });
      }
    });
    if (pluginsFeatureEnabled()) {
      scannedPlugins.forEach((p) => {
        const key = itemKeyOf(p);
        if (!seen.has(key)) {
          seen.add(key);
          out.push({ name: p.name, pluginId: p.pluginId, _cat: 'plug', plugin: p, sub: p.format });
        }
      });
    }
    return out;
  }

  function items() {
    if (String(cat).startsWith('col:')) {
      const cid = String(cat).slice(4);
      const memberSet = new Set(tagState.collections[cid] || []);
      return allLibraryItems().filter((it) => memberSet.has(itemKeyOf(it)));
    }
    if (cat === 'snaps') return (S.session.snapshots || []).map((s) => ({ name: s.name, sub: s.current ? 'current' : (s.when || ''), snap: true, current: !!s.current, raw: s }));
    const base = (HX.BROWSER.items[cat] || []).map(asItem);
    if (cat === 'user' && userPresets.length) {
      const prRows = userPresets.map((pr) => ({
        id: pr.id, name: pr.name, sub: pr.ext || pr.kind, kind: 'preset', preset: pr, group: 'Saved Presets (.alc / Tracks / Racks)',
      }));
      return prRows.concat(base);
    }
    return base;
  }
  let _plugIdxRef = null, _plugIdxLive = false, _plugIdxGroups = [];
  function getPluginIndex() {
    const liveReady = !!(HX.liveEngine && HX.liveEngine.plugins);
    if (_plugIdxRef === scannedPlugins && _plugIdxLive === liveReady) return _plugIdxGroups;
    _plugIdxRef = scannedPlugins;
    _plugIdxLive = liveReady;
    const byFormat = new Map();
    for (let i = 0; i < scannedPlugins.length; i++) {
      const p = scannedPlugins[i];
      const fmt = p.format || 'Other';
      const c = p.category || 'Other';
      const bad = p.status === 'failed' || p.status === 'blocklisted';
      const reason = p.reason || (p.status === 'failed' ? 'Scan failed' : p.status === 'blocklisted' ? 'Blocklisted' : '');
      const pw = what(p.name);
      const pd = descOf(p.name);
      const pt = tagsOf(p.name);
      const entry = {
        p, fmt, c, bad, reason,
        pw: bad ? '' : pw,
        info: bad ? plugName(p.name) + ' · ' + reason : plugName(p.name) + (pd ? ' · ' + pd : (pw ? ' · ' + pw : '')) + ' (' + fmt + ' · ' + c + ') · double-click or drag onto a track',
        hay: ((p.name || '') + ' ' + fmt + ' ' + c + ' ' + (p.maker || '') + ' ' + (p.reason || '') + ' ' + pw + ' ' + pd + ' ' + pt).toLowerCase(),
      };
      let byCat = byFormat.get(fmt);
      if (!byCat) { byCat = new Map(); byFormat.set(fmt, byCat); }
      let arr = byCat.get(c);
      if (!arr) { arr = []; byCat.set(c, arr); }
      arr.push(entry);
    }
    const groups = [];
    Array.from(byFormat.keys()).sort().forEach((fmt) => {
      const byCat = byFormat.get(fmt);
      const catsOut = [];
      Array.from(byCat.keys()).sort().forEach((cName) => {
        const itemsSorted = byCat.get(cName).sort((a, b) => a.p.name.localeCompare(b.p.name));
        catsOut.push({ cName, items: itemsSorted });
      });
      groups.push({ fmt, cats: catsOut });
    });
    _plugIdxGroups = groups;
    return groups;
  }

  function renderPluginsSection() {
    const frag = (typeof document !== 'undefined' && typeof document.createDocumentFragment === 'function')
      ? document.createDocumentFragment()
      : list;
    const bar = h('div.br-plug-bar');
    const pct = scanStatus.total > 0 ? Math.min(100, Math.round((scanStatus.scanned / scanStatus.total) * 100)) : 0;
    const label = scanStatus.scanning
      ? 'Scanning ' + scanStatus.scanned + '/' + (scanStatus.total || '?') + (scanStatus.current ? ' · ' + scanStatus.current : '…')
      : scannedPlugins.length + ' plug-ins';
    bar.append(h('span.br-plug-status', null, label));
    if (hasTool('plugin_rescan')) {
      bar.append(h('button.btn.ghost.br-rescan', {
        disabled: !!scanStatus.scanning,
        onclick: () => rescanPlugins(),
        'data-info': 'Rescan installed plug-ins',
      }, scanStatus.scanning ? 'Scanning…' : 'Rescan'));
    }
    frag.append(bar);
    if (scanStatus.scanning) {
      const prog = h('div.br-plug-prog', null, h('i', { style: { width: pct + '%' } }));
      frag.append(prog);
    }
    const groups = getPluginIndex();
    let totalMatched = 0;
    for (let gi = 0; gi < groups.length; gi++) {
      const g = groups[gi];
      let fmtHeader = null;
      for (let ci = 0; ci < g.cats.length; ci++) {
        const cObj = g.cats[ci];
        let catHeader = null;
        for (let ii = 0; ii < cObj.items.length; ii++) {
          const entry = cObj.items[ii];
          if (query && !matchesTokens(entry.hay, query)) continue;
          totalMatched++;
          if (!fmtHeader) {
            fmtHeader = h('div.br-item.folder', { 'data-format': g.fmt }, g.fmt);
            frag.append(fmtHeader);
          }
          if (!catHeader) {
            catHeader = h('div.br-item.subcat', { 'data-category': cObj.cName }, cObj.cName);
            frag.append(catHeader);
          }
          const p = entry.p;
          const bad = entry.bad;
          const reason = entry.reason;
          const pw = entry.pw;
          const info = entry.info;
          const row = h('div.br-item' + (selItem === p.pluginId ? '.sel' : '') + (bad ? '.plugin-bad' : ''), {
            draggable: bad ? 'false' : 'true',
            tabindex: bad ? '-1' : '0',
            title: bad ? reason : info,
            'data-plugin-id': p.pluginId,
            'data-status': p.status || 'ok',
            'data-info': info,
          }, h('i.ico.fx'), h('span.br-name', null, plugName(p.name)), pw ? h('span.what', null, pw) : null, bad ? h('small.br-reason', null, reason) : null);
          row.addEventListener('click', () => select(row, p.pluginId));
          row.addEventListener('dblclick', () => insertPlugin(null, p));
          row.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); insertPlugin(null, p); } });
          if (!bad) {
            row.addEventListener('dragstart', (e) => {
              HX._dragPlugin = p;
              if (e.dataTransfer) {
                e.dataTransfer.effectAllowed = 'copy';
                const payload = JSON.stringify(p);
                e.dataTransfer.setData('application/x-hypnomix-plugin', payload);
                e.dataTransfer.setData('application/x-hx-plugin', payload);
                e.dataTransfer.setData('text/plain', p.name);
              }
            });
            row.addEventListener('dragend', () => { HX._dragPlugin = null; });
          }
          frag.append(row);
        }
      }
    }
    if (!totalMatched) {
      if (query) {
        frag.append(emptyCard('search', 'No matching plug-ins',
          'Nothing in your scanned plug-ins matched "' + query + '".',
          [
            h('button.btn', { type: 'button', onclick: clearSearch }, 'Clear Search'),
            h('button.btn.ghost', { type: 'button', onclick: openStore }, 'Open Store ↗'),
          ]));
      } else {
        frag.append(emptyCard('plug', 'No scanned plug-ins',
          'Scan installed plug-ins or grab free instruments and effects from the Store.',
          [
            hasTool('plugin_rescan') ? h('button.btn.primary', {
              type: 'button',
              disabled: !!scanStatus.scanning,
              onclick: () => rescanPlugins(),
            }, scanStatus.scanning ? 'Scanning…' : 'Rescan Plug-ins') : null,
            h('button.btn', { type: 'button', onclick: openStore }, 'Get Free Plug-ins'),
          ]));
      }
    }
    if (frag !== list) list.append(frag);
  }

  function renderExternalProjectsSection() {
    const bar = h('div.br-plug-bar', null,
      h('span.br-plug-status', null, extProjects.length + ' external project' + (extProjects.length === 1 ? '' : 's')),
      h('button.btn.ghost.br-rescan', {
        type: 'button',
        onclick: () => askScanDawProjects(),
        'data-info': 'Scan your computer for DAW projects to bring into External Projects',
      }, 'Scan DAWs…'));
    list.append(bar);
    if (!extProjects.length) {
      if (popCount) popCount.textContent = '';
      list.append(emptyCard('folder', 'No external DAW projects yet',
        'Scan your computer for external DAW project files (.als, .logicx, .band, .ptx, .rpp, .dawproject, .flp, .bwproject, .song, .cpr, .aaf) to bring them into External Projects and import into a new HypnoDAW session.',
        [h('button.btn.primary', { type: 'button', onclick: () => askScanDawProjects() }, 'Scan DAW Projects…')]));
      return;
    }
    const filtered = extProjects.filter((it) => {
      if (!query) return true;
      const hay = ((it.name || '') + ' ' + (it.daw || '') + ' ' + (it.ext || '') + ' ' + (it.source_path || '') + ' ' + (it.path || '')).toLowerCase();
      return matchesTokens(hay, query);
    });
    if (popCount) popCount.textContent = filtered.length ? String(filtered.length) : '';
    if (!filtered.length) {
      list.append(emptyCard('search', 'No matching external projects',
        'Nothing in External Projects matched "' + query + '".',
        [
          h('button.btn', { type: 'button', onclick: clearSearch }, 'Clear Search'),
          h('button.btn.ghost', { type: 'button', onclick: () => askScanDawProjects() }, 'Scan DAWs…'),
        ]));
      return;
    }
    const byDaw = new Map();
    filtered.forEach((it) => {
      const g = it.daw || 'Other DAW';
      if (!byDaw.has(g)) byDaw.set(g, []);
      byDaw.get(g).push(it);
    });
    Array.from(byDaw.keys()).sort().forEach((dawLabel) => {
      list.append(h('div.br-item.folder', { title: dawLabel }, dawLabel));
      byDaw.get(dawLabel).slice().sort((a, b) => String(a.name || '').localeCompare(String(b.name || ''), undefined, { sensitivity: 'base', numeric: true })).forEach((it) => {
        const key = it.id || it.path || it.name;
        const projPath = it.source_path || it.path || '';
        const canExpand = /\.(ardour|als)$/i.test(projPath) || it.ext === '.ardour' || it.ext === '.als';
        const exp = expandedProjects.get(projPath);
        const toggleExpandProject = async () => {
          if (exp && exp.open) { exp.open = false; renderItems(); return; }
          const rec = exp || { open: true, loading: false, tracks: null, error: '' };
          rec.open = true;
          expandedProjects.set(projPath, rec);
          if (!rec.tracks && !rec.loading) {
            rec.loading = true;
            renderItems();
            try {
              if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
                const r = await HX.api.post('/api/daw/sounds/project_tracks', { path: projPath });
                rec.tracks = (r && Array.isArray(r.tracks)) ? r.tracks : [];
              } else {
                rec.tracks = [
                  { index: 0, id: key + '_t1', name: 'Drums', kind: 'audio', clip_count: 4, audio_files: [] },
                  { index: 1, id: key + '_t2', name: 'Bass', kind: 'midi', clip_count: 2, audio_files: [] },
                  { index: 2, id: key + '_t3', name: 'Lead Synth', kind: 'midi', clip_count: 3, audio_files: [] },
                ];
              }
            } catch (err) {
              rec.error = err.message || 'Could not inspect project tracks';
              rec.tracks = [];
            } finally {
              rec.loading = false;
            }
          }
          renderItems();
        };
        const expandBtn = canExpand ? h('button.br-proj-exp', {
          type: 'button',
          'aria-expanded': String(!!(exp && exp.open)),
          'aria-label': 'Expand tracks in ' + it.name,
          title: 'Expand project to browse and import individual tracks',
          onclick: (e) => { e.stopPropagation(); toggleExpandProject(); },
        }, (exp && exp.open) ? '▾' : '▸') : null;
        const acts = h('div.br-extproj-acts');
        if (it.openable) {
          acts.append(h('button.snap-go.br-imp-go', {
            type: 'button',
            title: 'Open ' + it.name + ' in HypnoDAW',
            onclick: (e) => { e.stopPropagation(); openOrImportExtProject(it); },
          }, 'Open'));
        } else if (it.importable) {
          acts.append(h('button.snap-go.br-imp-go', {
            type: 'button',
            title: 'Create a new HypnoDAW session imported from ' + it.name,
            onclick: (e) => { e.stopPropagation(); openOrImportExtProject(it); },
          }, 'Import'));
        }
        if (it.audio_folder) {
          acts.append(h('button.snap-go', {
            type: 'button',
            title: 'Browse audio stems & recordings in this project folder',
            onclick: (e) => { e.stopPropagation(); browseExternalProjectAudio(it); },
          }, 'Audio'));
        }
        acts.append(h('button.br-place-rm', {
          type: 'button',
          'aria-label': 'Remove ' + it.name,
          title: 'Remove from External Projects (original files stay untouched)',
          onclick: (e) => { e.stopPropagation(); removeExternalProject(it); },
        }, '×'));

        const info = it.name + ' (' + dawLabel + ' ' + (it.ext || '') + ')'
          + (it.source_path ? ' · ' + it.source_path : '')
          + (it.importable ? ' · double-click or click Import to create a HypnoDAW session' : it.openable ? ' · double-click or click Open' : '');
        const row = h('div.br-item.br-extproj-row' + (selItem === key ? '.sel' : '') + (it.exists === false ? '.off' : ''), {
          tabIndex: 0,
          role: 'button',
          'data-extproj-id': it.id || '',
          'data-info': info,
          onkeydown: (e) => {
            if (e.target !== row) return;
            if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); select(row, key); openOrImportExtProject(it); }
          },
        }, expandBtn || h('i.ico'), h('span.br-name', null, it.name), it.ext ? h('small', null, it.ext) : null, acts);
        row.addEventListener('click', () => select(row, key));
        row.addEventListener('dblclick', () => openOrImportExtProject(it));
        list.append(row);
        if (exp && exp.open) {
          if (exp.loading) {
            list.append(h('div.br-proj-track-row.loading', null, 'Reading project tracks…'));
          } else if (exp.error) {
            list.append(h('div.br-proj-track-row.err', null, exp.error));
          } else if (Array.isArray(exp.tracks)) {
            if (!exp.tracks.length) {
              list.append(h('div.br-proj-track-row.empty', null, 'No tracks found inside project file'));
            } else {
              exp.tracks.forEach((tr) => {
                const importOneTrack = async () => {
                  if (HX.addTrack) HX.addTrack(tr.kind === 'midi' ? 'midi' : 'audio');
                  if (tr.audio_files && tr.audio_files.length && HX.importAudio && HX.mcp && HX.mcp.connected) {
                    const abs = tr.audio_files.filter((af) => /^(?:\/|[A-Za-z]:[\\/])/.test(af));
                    if (abs.length) await HX.importAudio(abs, { beat: HX.pos ? HX.pos() : 0 }).catch(() => {});
                  }
                  HX.toast && HX.toast('Imported track "' + tr.name + '" from ' + it.name);
                };
                list.append(h('div.br-proj-track-row', {
                  draggable: 'true',
                  'data-project-track': tr.name,
                  title: 'Import track "' + tr.name + '" (' + tr.kind + ', ' + (tr.clip_count || 0) + ' clips)',
                  ondblclick: () => importOneTrack(),
                },
                  h('span.br-pt-kind', null, tr.kind === 'midi' ? 'MIDI' : 'AUD'),
                  h('span.br-name', null, tr.name),
                  h('small', null, (tr.clip_count || 0) + ' clip' + (tr.clip_count === 1 ? '' : 's')),
                  h('button.snap-go', { type: 'button', onclick: (ev) => { ev.stopPropagation(); importOneTrack(); } }, '+ Import')));
              });
            }
          }
        }
      });
    });
    if (!query) {
      list.append(h('div.br-note', null,
        'Stored safely in External Projects (original DAW projects are only read, never altered):',
        h('code', null, extProjectsDir)));
    }
  }

  const placeName = (k) => {
    if (k === 'extproj') return 'External Projects';
    const p = SN.data && SN.data.places.find((x) => x.id === k);
    return p ? p.name : null;
  };
  function openItemTagMenu(x, y, it, key) {
    if (!HX.openContextMenu) return;
    const curTags = BT.getTags(key);
    const itemsList = [
      { header: it.name || key },
      isSound(it) && { label: 'Find Similar Sounds…', run: () => HX.findSimilarSounds(it) },
      { label: 'Add Custom Tag…', run: async () => {
        const ans = typeof HX.promptDialog === 'function'
          ? await HX.promptDialog({ title: 'Add Custom Tag', label: 'Add tag to ' + (it.name || key) + ':', value: '', confirmLabel: 'Add Tag' })
          : (typeof prompt === 'function' ? prompt('Add tag to ' + (it.name || key) + ':', '') : null);
        if (ans && ans.trim()) BT.toggleTag(key, ans.trim());
      } },
      { sep: true },
      ...COLLECTIONS.map((col) => ({
        label: 'Collection: ' + col.name,
        kbd: col.id,
        checked: (tagState.collections[col.id] || []).includes(key),
        run: () => BT.toggleCollection(key, col.id),
      })),
      { sep: true },
      ...(tagState.custom_tags || []).slice(0, 10).map((tg) => ({
        label: 'Tag: ' + tg,
        checked: curTags.includes(tg),
        run: () => BT.toggleTag(key, tg),
      })),
    ];
    HX.openContextMenu(x, y, itemsList, (it.name || 'Item') + ' tags and collections');
  }

  function renderItems() {
    list.innerHTML = '';
    if (popTitle) popTitle.textContent = popTitleFor(cat);
    if (similarState) {
      list.append(h('div.br-plug-bar.br-sim-bar', null,
        h('span.br-plug-status', null, 'Similar to: ' + similarState.targetName),
        h('button.btn.ghost', { type: 'button', onclick: () => { similarState = null; renderItems(); } }, 'Back')));
    }
    if (!similarState && cat === 'extproj') {
      renderExternalProjectsSection();
      return;
    }
    if (!similarState && cat === 'plug' && pluginsFeatureEnabled()) {
      if (!query) {
        list.append(h('div.br-custom-ai-bar', null,
          h('button.br-custom-ai-btn', {
            type: 'button',
            id: 'btnBrowserCustomDevice',
            onclick: () => HX.customDeviceBuilder && HX.customDeviceBuilder.open({ kind: 'instrument_rack' }),
            'data-info': 'Build a custom AI MIDI instrument or FX rack with 8 macro knobs',
          }, '+ Custom AI Instrument / FX')));
      }
      renderPluginsSection();
      /* plug-ins on the disk the engine does not list (SN.fill): greyed, never insertable */
      const off = query ? [] : (HX.BROWSER.items.plug || []).filter((x) => x && x.off);
      if (off.length) {
        list.append(h('div.br-item.folder', null, 'Installed, not scanned'));
        off.forEach((it) => list.append(h('div.br-item.off', { 'data-info': hint('plug', it) }, h('i.ico.fx'), h('span.br-name', null, it.name), h('small', null, it.sub))));
      }
      if (!query && SN.data) footNote();
      return;
    }
    if (!similarState && (cat === 'inst' || cat === 'afx') && !query) {
      list.append(h('div.br-custom-ai-bar', null,
        h('button.br-custom-ai-btn', {
          type: 'button',
          id: cat === 'inst' ? 'btnBrowserCustomInst' : 'btnBrowserCustomFx',
          onclick: () => HX.customDeviceBuilder && HX.customDeviceBuilder.open({ kind: cat === 'inst' ? 'instrument_rack' : 'fx_rack' }),
          'data-info': 'Design a custom AI MIDI instrument or FX rack with 8 macro knobs and optional free upgrades from the Store',
        }, cat === 'inst' ? '+ Custom AI MIDI Instrument' : '+ Custom AI FX Device')));
    }
    if (!similarState && cat === 'snaps' && !query) {
      const bar = h('div.snap-bar', null,
        h('button.btn', { type: 'button', id: 'btnNewSnapshot', onclick: () => HX.newSnapshot && HX.newSnapshot(), 'data-info': 'Save a quick snapshot of the open session (session_quick_snapshot)' }, 'New snapshot'));
      list.append(bar);
    }
    if (!similarState && cat === 'user' && !query) {
      list.append(h('div.snap-bar.br-preset-bar', null,
        h('button.btn.ghost', { type: 'button', onclick: () => saveCurrentPreset('clip'), 'data-info': 'Save selected clip as a reusable .alc preset in User Library' }, '+ Clip (.alc)'),
        h('button.btn.ghost', { type: 'button', onclick: () => saveCurrentPreset('track'), 'data-info': 'Save selected track and device chain to User Library' }, '+ Track'),
        h('button.btn.ghost', { type: 'button', onclick: () => saveCurrentPreset('default_track'), 'data-info': 'Save selected track setup as Default Track template' }, 'Default Track')));
    }
    let arr = similarState ? similarState.items.slice() : items();
    if (!similarState && !query) arr = withTurnaroundPresets(sortRows(arr, cat));   /* after the sort, so the presets stay under it */
    const toks = queryTokens(query);
    if (!similarState && toks.length) {
      arr = [];
      const seen = new Set();                 // a file is listed in its category and in its place: once is enough
      Object.keys(HX.BROWSER.items).forEach((k) => HX.BROWSER.items[k].forEach((n) => {
        const it = asItem(n);
        const key = itemKeyOf(it);
        const userTagsStr = BT.getTags(key).join(' ');
        const hay = it.id
          ? (it.name + ' ' + (it.group || '') + ' ' + (it.sub || '') + ' ' + (it.kind || '') + ' ' + userTagsStr)
          : ((typeof n === 'string' ? n : it.name) + ' ' + what(it.name) + ' ' + (it.cat || '') + ' ' + (it.type || '') + ' ' + (it.sub || '') + ' ' + (it.group || '') + ' ' + descOf(it.name) + ' ' + tagsOf(it.name) + ' ' + userTagsStr);
        if (!matchesTokens(hay, toks) || (it.id && seen.has(it.id))) return;
        if (it.id) seen.add(it.id);
        arr.push(Object.assign({}, it, { _cat: k }));
      }));
      if (pluginsFeatureEnabled()) {
        scannedPlugins.forEach((p) => {
          const userTagsStr = BT.getTags(p.pluginId || p.name).join(' ');
          const hay = (p.name || '') + ' ' + (p.format || '') + ' ' + (p.category || '') + ' ' + (p.maker || '') + ' ' + userTagsStr;
          if (!matchesTokens(hay, toks)) return;
          arr.push({ name: p.name, _cat: 'plug', plugin: p, sub: p.status === 'failed' || p.status === 'blocklisted' ? (p.reason || p.status) : p.format });
        });
      }
    }
    if (activeFilterTags.size) {
      const reqTags = Array.from(activeFilterTags);
      arr = arr.filter((it) => {
        const k = itemKeyOf(it);
        const itemTags = BT.getTags(k);
        const hay = ((it.name || '') + ' ' + (it.group || '') + ' ' + (it.cat || '') + ' ' + (it.sub || '') + ' ' + itemTags.join(' ')).toLowerCase();
        return reqTags.every((tg) => itemTags.includes(tg) || hay.includes(tg.toLowerCase()));
      });
    }
    const totalCount = arr.length;
    if (popCount) popCount.textContent = totalCount ? String(totalCount) : '';
    const more = Math.max(0, totalCount - rowLimit);
    if (more) arr = arr.slice(0, rowLimit);
    if (!arr.length) emptyState();
    let lastCat = null, lastGroup = null;
    const catNameById = new Map();
    (HX.BROWSER.cats || []).forEach((c) => catNameById.set(c.id, c.name));
    (HX.BROWSER.places || []).forEach((c) => catNameById.set(c.id, c.name));
    const frag = (typeof document !== 'undefined' && typeof document.createDocumentFragment === 'function')
      ? document.createDocumentFragment()
      : list;
    arr.forEach((it) => {
      const hdr = (!similarState && query) ? it._cat : it.cat;
      if (hdr && hdr !== lastCat) {
        lastCat = hdr;
        frag.append(h('div.br-item.folder', null, placeName(hdr) || catNameById.get(hdr) || hdr));
      }
      const grp = it._type || it.group;
      if (!hdr && grp && grp !== lastGroup) { lastGroup = grp; frag.append(h('div.br-item.folder', { title: grp }, grp)); }
      const k = it._cat || cat, snd = isSound(it), key = itemKeyOf(it);
      const ico = h('i.ico' + (k === 'afx' || k === 'mfx' || k === 'plug' || k === 'hx' ? '.fx' : '') + (it.snap ? '.snap' : ''));
      const sub = similarState && it.score_pct != null ? (it.score_pct + '% match') : (snd ? fmtMeta(it) : it.sub);
      const w = snd || it.snap || it.off || it.preset ? '' : what(it.name);   /* a plug-in's 1 to 3 words; never for a sound or a snapshot that shares a name */
      const colDots = BT.getCollections(key).map((col) => h('i.br-row-col-dot', { title: col.name + ' Collection', style: { background: col.color } }));
      const playBtn = snd ? h('button.br-play', {
        type: 'button', tabIndex: -1, 'aria-label': 'Preview ' + it.name, 'data-id': it.id,
        onclick: (e) => { e.stopPropagation(); select(row, key, true); playPreview(it); },
        ondblclick: (e) => e.stopPropagation(),
      }, previewing && previewing.id === it.id ? '■' : '▶') : null;
      const simBtn = snd ? h('button.br-sim-btn', {
        type: 'button', tabIndex: -1, 'aria-label': 'Find similar sounds to ' + it.name, title: 'Find Similar Sounds',
        onclick: (e) => { e.stopPropagation(); HX.findSimilarSounds(it); },
        ondblclick: (e) => e.stopPropagation(),
      }, '≈') : null;
      const switchBtn = it.snap && !it.current
        ? h('button.snap-go', { type: 'button', onclick: (e) => { e.stopPropagation(); HX.switchSnapshot && HX.switchSnapshot(it.raw); }, 'data-info': 'Switch to snapshot ' + it.name }, 'Open')
        : null;
      const bad = it.plugin && (it.plugin.status === 'failed' || it.plugin.status === 'blocklisted');
      const interactive = !it.off && !bad;
      const shown = it.plugin || k === 'hx' || k === 'afx' || k === 'inst' || k === 'plug' ? plugName : String;   /* our plug-ins as HypnoMix …; other files keep their names */
      const row = h('div.br-item' + (selItem === key ? '.sel' : '') + (it.current ? '.cur' : '') + (it.off ? '.off' : '') + (bad ? '.plugin-bad' : '') + (it.kind === 'kit' ? '.kit' : ''), {
        'data-info': shown(hint(k, it)),
        'data-item-key': key,
        'aria-current': it.current ? 'true' : undefined,
        draggable: (snd || (it.plugin && !bad)) ? 'true' : undefined,
        tabIndex: interactive ? 0 : undefined,
        role: interactive ? 'button' : undefined,
        'aria-label': snd ? it.name + ' · Space previews, Enter puts it on the selected track' : (interactive ? shown(it.name) + ' · Enter to add' : undefined),
        onkeydown: interactive ? (e) => {
          if (e.target !== row) return;
          if (!e.metaKey && !e.ctrlKey && !e.altKey && /^[1-7]$/.test(e.key)) {
            e.preventDefault(); e.stopPropagation();
            BT.toggleCollection(key, e.key);
            return;
          }
          if (e.key === 'Enter') {
            e.preventDefault(); e.stopPropagation();
            select(row, key);
            if (hotSwapState.active) { applyHotSwapItem(k, it); return; }
            if (snd) HX.browserImport(it);
            else if (it.plugin) insertPlugin(null, it.plugin);
            else activate(k, it);
          } else if (snd && e.key === ' ') {
            e.preventDefault(); e.stopPropagation();
            select(row, key, true);
            playPreview(it);
          }
        } : undefined,
      }, playBtn || ico, ...colDots, h('span.br-name', null, shown(it.name)), w ? h('span.what', null, w) : null, sub ? h('small', null, sub) : null, simBtn, switchBtn);
      if (snd) {
        row.addEventListener('dragstart', (e) => {
          const sec = Number(it.seconds || it.dur || it.duration || 0);
          const bpm = Number(it.bpm || 0);
          const payload = {
            id: it.id,
            name: it.name,
            seconds: Number.isFinite(sec) && sec > 0 ? sec : null,
            bpm: Number.isFinite(bpm) && bpm > 0 ? bpm : null,
          };
          HX._dragBrowserAudio = payload;
          if (!e.dataTransfer) return;
          e.dataTransfer.effectAllowed = 'copy';
          e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(payload));
        });
        row.addEventListener('dragend', () => {
          if (HX._dragBrowserAudio && HX._dragBrowserAudio.id === it.id) HX._dragBrowserAudio = null;
        });
      } else if (it.plugin && !bad) {
        row.addEventListener('dragstart', (e) => {
          HX._dragPlugin = it.plugin;
          if (!e.dataTransfer) return;
          e.dataTransfer.effectAllowed = 'copy';
          const payload = JSON.stringify({
            uniqueId: it.plugin.uniqueId || '',
            pluginId: it.plugin.pluginId || '',
            name: it.plugin.name || it.name || '',
            type: it.plugin.type || '',
          });
          e.dataTransfer.setData('application/x-hx-plugin', payload);
          e.dataTransfer.setData('application/x-hypnomix-plugin', payload);
          e.dataTransfer.setData('text/plain', it.plugin.name || it.name || '');
        });
        row.addEventListener('dragend', () => { HX._dragPlugin = null; });
      }
      row.addEventListener('click', () => {
        select(row, key);
        if (hotSwapState.active && interactive) applyHotSwapItem(k, it);
      });
      row.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        select(row, key, true);                 /* a right-click picks the row for its menu: it does not start a sound */
        openItemTagMenu(e.clientX, e.clientY, it, key);
      });
      row.addEventListener('dblclick', () => (it.plugin ? insertPlugin(null, it.plugin) : activate(k, it)));
      frag.append(row);
    });
    if (frag !== list) list.append(frag);
    if (more) {
      list.append(h('div.br-more-bar', null,
        h('button.btn.ghost.br-show-more', {
          type: 'button',
          onclick: () => { rowLimit += ROWS_MAX; renderItems(); },
        }, 'Show ' + Math.min(more, ROWS_MAX) + ' more (' + more + ' remaining)'),
        more <= 2000 ? h('button.btn.ghost', {
          type: 'button',
          onclick: () => { rowLimit = totalCount; renderItems(); },
        }, 'Show all ' + totalCount) : null));
    }
    if (!query && !similarState && SN.data) footNote();
  }
  /* `quiet` is for a caller that plays or stops the preview itself (the row's ▶ button, Space) or wants none (the
     right-click menu). playPreview() is a toggle, so with Auto-Preview on (the default) the ▶ button used to start
     the sound here and stop it again in the same click: it played nothing, and ■ restarted the sound instead of
     stopping it. Auto-preview itself only ever starts a sound: clicking the row that is playing leaves it playing. */
  function select(row, key, quiet) {
    selItem = key;
    HX.$$('.br-item', list).forEach((r) => r.classList.remove('sel'));
    row.classList.add('sel');
    updatePreviewUI();
    if (!quiet && HX.isBrowserAutoPreview && HX.isBrowserAutoPreview()) {
      const sel = selected();
      if (sel && sel.id && !(previewing && previewing.id === sel.id)) playPreview(sel);
    }
  }

  /* what an empty list says: where its sounds come from */
  function emptyState() {
    const put = (el) => list.append(el);
    const d = SN.data, real = SOUND_CATS.includes(cat) ? HX.mcp.connected : placeKey(cat);
    if (query) {
      return put(emptyCard('search', 'No matches',
        'No sounds, effects, or plug-ins matched "' + query + '".',
        [
          h('button.btn', { type: 'button', onclick: clearSearch }, 'Clear Search'),
          h('button.btn.ghost', { type: 'button', onclick: openStore }, 'Open Store ↗'),
        ]));
    }
    if (cat === 'plug') {
      return put(emptyCard('plug', 'No scanned plug-ins',
        'Scan installed plug-ins or grab free instruments and effects from the Store.',
        [
          hasTool('plugin_rescan') ? h('button.btn.primary', {
            type: 'button',
            disabled: !!scanStatus.scanning,
            onclick: () => rescanPlugins(),
          }, scanStatus.scanning ? 'Scanning…' : 'Rescan Plug-ins') : null,
          h('button.btn', { type: 'button', onclick: openStore }, 'Get Free Plug-ins'),
        ]));
    }
    if (!real || !(HX.api && HX.api.inApp)) {
      if (cat === 'proj') {
        return put(emptyCard('folder', 'No audio in this project yet',
          'Record, drop files onto the lanes, or double-click a sound under Sounds or Drums.',
          [
            h('button.btn', { type: 'button', onclick: () => pick('sounds') }, 'Browse Sounds'),
            h('button.btn', { type: 'button', onclick: () => pick('drums') }, 'Browse Drums'),
          ]));
      }
      return put(emptyCard('folder', HX.mcp.connected ? 'Nothing here yet' : 'No matches',
        HX.mcp.connected ? 'The engine lists nothing here yet.' : 'Try another category or browse free packs in the Store.',
        [
          h('button.btn', { type: 'button', onclick: () => pick('sounds') }, 'Browse Sounds'),
          h('button.btn.ghost', { type: 'button', onclick: openStore }, 'Open Store ↗'),
        ]));
    }
    if (!d) {
      return put(emptyCard('folder', SN.error ? 'Could not list sounds' : 'Listing sounds…',
        SN.error ? friendlyBrowserError(SN.error) : 'Scanning your folders for audio files…',
        SN.error ? [h('button.btn', { type: 'button', onclick: () => SN.load(true) }, 'Retry')] : null));
    }
    if (cat === 'proj') {
      return put(emptyCard('folder', HX.mcp.connected ? 'No audio in this session yet' : 'No session is open',
        HX.mcp.connected
          ? 'Record, drop files onto the lanes, or double-click a sound under Sounds or Drums.'
          : 'Open a session or start exploring Sounds and Drums.',
        [
          h('button.btn', { type: 'button', onclick: () => pick('sounds') }, 'Browse Sounds'),
          h('button.btn', { type: 'button', onclick: () => pick('drums') }, 'Browse Drums'),
        ]));
    }
    if (cat === 'user') {
      return put(emptyCard('folder', 'User Library is empty',
        ['Your own sounds. Put audio files (wav, aiff, flac, mp3, ogg) in ', h('code', null, d.folders.user), ' and they are listed here and in the categories above.'],
        [
          h('button.btn', { type: 'button', onclick: () => pick('sounds') }, 'Browse Sounds'),
          h('button.btn.ghost', { type: 'button', onclick: openStore }, 'Open Store ↗'),
        ]));
    }
    if (cat === 'other') {
      const o = d.other_apps;
      if (!o.found.length) {
        return put(emptyCard('folder', 'No other music libraries found',
          'No other music program’s loops or samples were found on this computer.',
          [h('button.btn', { type: 'button', onclick: openStore }, 'Open Store ↗')]));
      }
      if (!o.on) {
        return put(emptyCard('folder', 'List loops from other apps',
          'Other music programs keep loops and samples on this computer (' + o.found.join(', ') + '). HypnoMix can list them here and under Sounds, Drums and Samples. It only reads them: nothing is copied, moved or changed until you put one on a track.',
          [h('button.btn.primary', { type: 'button', onclick: () => SN.setting('other_apps', true) }, 'List them')]));
      }
      return put(emptyCard('folder', 'Nothing found in other apps',
        'Nothing was found in: ' + o.found.join(', ') + '.'));
    }
    if (cat.startsWith('place:')) {
      const p = d.places.find((x) => x.id === cat);
      if (p && p.missing) {
        return put(emptyCard('folder', 'Folder not found',
          'This folder is not available right now (' + p.path + '). Reconnect the drive, remove it from Places, or add another folder.',
          [
            p.removable ? h('button.btn', { type: 'button', onclick: () => removePlace(p) }, 'Remove Missing Folder') : null,
            h('button.btn.ghost', { type: 'button', onclick: askAddPlace }, 'Add Another Folder…'),
          ]));
      }
      return put(emptyCard('folder', 'No audio files in this folder',
        'Add wav, aiff, flac, mp3, or ogg files to this folder to list them.',
        [h('button.btn.ghost', { type: 'button', onclick: () => SN.load(true) }, 'Refresh Folder')]));
    }
    put(emptyCard('folder', 'Nothing here yet', 'Explore Sounds, Drums, or free packs in the Store.', [
      h('button.btn', { type: 'button', onclick: () => pick('sounds') }, 'Browse Sounds'),
    ]));
  }
  function footNote() {
    const d = SN.data, note = (...kids) => list.append(h('div.br-note', null, ...kids));
    if (SOUND_CATS.includes(cat) && HX.mcp.connected) {
      note('Built-in sounds are made by HypnoMix itself, at this session’s tempo, and are free to use in anything. ' + (d.packs.length ? 'Packs: ' + d.packs.map((p) => p.name + (p.licence ? ' (' + p.licence + ')' : '')).join(', ') + '. ' : '')
        + (d.other_apps.found.length && !d.other_apps.on ? 'Sounds from your other music programs: see Other Apps. ' : '') + 'More free kits and packs: Store.');
      if (cat === 'drums') note(HX.drumKit && HX.drumKit.ready() ? 'Double-click a kit for a new drum track that plays it.' : 'A kit here is its loops and hits. A drum track that plays a kit from notes waits for the next engine.');
    }
    if (cat === 'plug' && d.plugins_off) note(d.plugins_off + ' plug-in' + (d.plugins_off > 1 ? 's' : '') + ' on this computer (greyed) ' + (d.plugins_off > 1 ? 'are' : 'is') + ' installed but not offered by the engine: it has not scanned VST3 / Audio Unit plug-ins yet, so they cannot be added.');
    if (cat === 'other' && d.other_apps.on) note(h('button.btn.ghost', { type: 'button', onclick: () => SN.setting('other_apps', false) }, 'Stop listing other apps'));
    if (d.cut && (SOUND_CATS.includes(cat) || placeKey(cat))) note('A folder here is very large: only its first ' + d.max_files + ' files (or the first ' + d.max_scan + ' things in it) are listed.');
  }
  /* what a plug-in of the engine's list is, in 1 to 3 words ("room reverb"): shown next to its name, and searched */
  const what = (n) => (HX.liveEngine && HX.liveEngine.plugins && HX.liveEngine.whatFor(n)) || '';
  const descOf = (n) => (HX.liveEngine && HX.liveEngine.plugins && HX.liveEngine.descFor && HX.liveEngine.descFor(n)) || '';
  const tagsOf = (n) => ((HX.liveEngine && HX.liveEngine.plugins && HX.liveEngine.tagsFor && HX.liveEngine.tagsFor(n)) || []).join(' ');
  function hint(k, it) {
    if (it.taPreset != null) return it.name + ' · double-click: add HypnoMix Turnaround to the selected track with this preset';
    if (it.plugin) {
      const bad = it.plugin.status === 'failed' || it.plugin.status === 'blocklisted';
      const pd = bad ? '' : descOf(it.plugin.name);
      return bad ? it.plugin.name + ' · ' + (it.plugin.reason || it.plugin.status) : it.plugin.name + (pd ? ' · ' + pd : '') + ' · double-click to add to the selected track';
    }
    if (it.off) return it.name + ' · installed on this computer, but the engine has not scanned it, so it cannot be added yet';
    if (it.id) return it.name + (fmtMeta(it) ? ' · ' + fmtMeta(it) : '') + ' · ▶ or Space: hear it · double-click: new track at the playhead · Enter: onto the selected track · or drag onto a track'
      + (it.kind === 'loop' && it.src === 'built-in' ? ' · made at ' + S.session.tempo + ' bpm' : '') + (it.kind === 'kit' ? ' · this is the kit’s demo: its loops are listed under it, its hits under Samples' : '') + (it.note ? ' · ' + it.note : '');
    const w = it.snap ? '' : what(it.name);
    const pd = it.snap ? '' : descOf(it.name);
    if (pd) return it.name + ' · ' + pd + ' · double-click to add to the selected track';
    if (w) return it.name + ' · ' + w + ' · double-click to add to the selected track';
    if (k === 'mfx') return it.name + ' · double-click to add to the selected MIDI track';
    if (k === 'afx' || k === 'plug' && HX.mcp.connected || k === 'hx' && /^(hx|hypnomix) /i.test(it.name)) return it.name + ' · double-click to add to the selected track';
    if (it.name === 'Scan session…') return 'Run a HypnoMix scan and open Review';
    if (it.name === 'Vocal level check') return 'Ask the Assistant to check vocal levels';
    if (it.snap) return it.current ? 'Current snapshot · ' + it.name : 'Snapshot · ' + it.name + ' · double-click or press Open to switch';
    return it.name;
  }
  function activate(k, it) {
    if (it && (it.pluginId === 'hx:modular-rack' || (k === 'inst' && /^modular rack$/i.test(String(it.name || ''))))) {
      if (HX.modularPlugin && typeof HX.modularPlugin.open === 'function') {
        HX.modularPlugin.open({ mode: 'full' });
        return;
      }
    }
    if (it.off) return HX.toast(it.name + ' is installed, but the engine has not scanned it, so it cannot be added yet', 4200);
    if (it.preset) {
      const p = it.preset;
      if (p.kind === 'clip' && p.payload && p.payload.clip) {
        const t = HX.track && HX.track(S.ui.trackId);
        if (t && !t.isMaster && !t.isReturn) {
          const pc = p.payload.clip;
          if (pc.kind === 'midi' && t.kind === 'midi' && typeof HX.insertEmptyMidiClip === 'function') {
            HX.insertEmptyMidiClip({
              trackId: t.id,
              start: HX.pos ? HX.pos() : 0,
              beats: Number(pc.len) || 4,
              name: pc.name || p.name,
              color: pc.color || t.color,
              notes: Array.isArray(pc.notes) ? pc.notes : [],
            });
          } else {
            const clipCopy = Object.assign({ id: 'preset_' + Date.now().toString(36), start: HX.pos ? HX.pos() : 0 }, JSON.parse(JSON.stringify(pc)));
            t.clips = t.clips || [];
            t.clips.push(clipCopy);
            if (HX.select) HX.select(t.id, clipCopy.id);
            if (HX.arrange) HX.arrange.dirty = true;
          }
          HX.toast && HX.toast('Loaded clip preset ' + p.name + ' onto ' + t.name);
        } else {
          HX.toast && HX.toast('Select an audio or MIDI track to load ' + p.name);
        }
        return;
      }
      if ((p.kind === 'track' || p.kind === 'default_track') && p.payload && p.payload.track) {
        const spec = p.payload.track;
        const beforeCount = (S.session && Array.isArray(S.session.tracks)) ? S.session.tracks.length : 0;
        const addRes = HX.addTrack ? HX.addTrack(spec.kind === 'midi' ? 'midi' : 'audio') : null;
        Promise.resolve(addRes).then(() => {
          const tracks = (S.session && Array.isArray(S.session.tracks)) ? S.session.tracks : [];
          const added = tracks.length > beforeCount ? tracks[tracks.length - 1] : (HX.track && HX.track(S.ui.trackId));
          if (added && !added.isMaster && !added.isReturn) {
            if (spec.name) added.name = spec.name;
            if (spec.color) added.color = spec.color;
            if (typeof spec.faderDb === 'number') {
              added.faderDb = spec.faderDb;
              if (typeof HX.live === 'function') HX.live({ trackId: added.id, param: 'fader' }, spec.faderDb);
            }
            if (typeof spec.pan === 'number') {
              added.pan = spec.pan;
              if (typeof HX.live === 'function') HX.live({ trackId: added.id, param: 'pan' }, spec.pan);
            }
            if (Array.isArray(spec.devices) && spec.devices.length) {
              added.devices = JSON.parse(JSON.stringify(spec.devices));
              if (HX.mcp && HX.mcp.connected && (!HX.mcp.has || HX.mcp.has('plugin_add_by_unique_id'))) {
                spec.devices.forEach((dv) => {
                  if (dv && dv.uniqueId) {
                    HX.mcp.call('plugin_add_by_unique_id', { id: String(added.id), uniqueId: String(dv.uniqueId) }).catch(() => {});
                  }
                });
              }
            }
            HX.emit && HX.emit('session-light');
            HX.emit && HX.emit('devices');
          }
        }).catch(() => {});
        HX.toast && HX.toast('Loaded track preset ' + p.name);
        return;
      }
      HX.toast && HX.toast('Loaded preset ' + p.name);
      return;
    }
    if (it.kind === 'kit' && HX.drumKit && HX.drumKit.ready()) return HX.drumKit.newTrack(it);
    if (it.id) return HX.browserPlace(it, { beat: HX.pos() });
    if (it.snap && it.raw) return HX.switchSnapshot && HX.switchSnapshot(it.raw);
    if (it.name === 'Scan session…') return HX.runScan();
    if (it.name === 'Vocal level check') return HX.assistantAsk('Check the vocal levels line to line');
    if (k === 'mfx' && HX.midiFx) {
      const t = HX.track && HX.track(S.ui.trackId);
      if (!t || t.kind !== 'midi') {
        HX.toast('Select a MIDI track to add ' + it.name, 3200);
        return;
      }
      const def = (it.midiFxType && HX.midiFx.BY_TYPE[it.midiFxType])
        || (HX.midiFx.CATALOG || []).find((d) => d.name === it.name || d.type === it.name);
      if (!def) return;
      const fx = HX.midiFx.addEffect(t, def.type);
      HX.toast('Added ' + fx.name + ' to ' + t.name);
      S.ui.bottom = 'devices'; HX.emit('devices', t.id); HX.emit('session-light');
      return;
    }
    if (it.taPreset != null) return TA.addWithPreset(it.taPreset);
    if (HX.liveEngine && HX.liveEngine.browserActivate(k, it)) return;
    /* beside the engine, Entrancer and Turnaround are its real Lua plug-ins: never a stand-in device that makes no sound */
    if (HX.mcp.connected && (k === 'hx' || k === 'afx') && /entrancer|turnaround/i.test(it.name)) {
      return HX.toast(it.name + ' is not in this engine yet: restart Studio so it copies the HypnoMix scripts', 4200);
    }
    if (k === 'afx' || (k === 'hx' && (/^(hx|hypnomix) /i.test(it.name) || /entrancer|turnaround|tempo follower/i.test(it.name)))) {
      const t = HX.track(S.ui.trackId);
      if (!t) return HX.toast && HX.toast('Pick a track first');
      const cleanName = it.name.replace(/ \(.*\)$/, '');
      const isHx = /entrancer|turnaround|tempo follower|^(hx|hypnomix) /i.test(cleanName);
      const d = {
        id: 'd' + Date.now(),
        name: cleanName,
        kind: /EQ/.test(it.name) ? 'eq' : /Comp/.test(it.name) ? 'comp' : /Reverb/.test(it.name) ? 'reverb' : 'hx',
        appSide: isHx,
        on: true,
        params: [{ n: 'Amount', v: 50, min: 0, max: 100, unit: '%' }, { n: 'Mix', v: 100, min: 0, max: 100, unit: '%' }],
      };
      if (d.kind === 'eq') d.params = [{ n: 'Low', v: 0, min: -12, max: 12, unit: 'dB' }, { n: 'Lo-Mid', v: 0, min: -12, max: 12, unit: 'dB' }, { n: 'Hi-Mid', v: 0, min: -12, max: 12, unit: 'dB' }, { n: 'High', v: 0, min: -12, max: 12, unit: 'dB' }, { n: 'HPF', v: 20, min: 20, max: 400, unit: 'Hz', log: true }, { n: 'Output', v: 0, min: -12, max: 12, unit: 'dB' }];
      else if (/entrancer/i.test(cleanName)) d.params = [{ n: 'Filter', v: 0, min: -100, max: 100, unit: '%' }, { n: 'Washout', v: 0, min: 0, max: 100, unit: '%' }, { n: 'Reverb', v: 20, min: 0, max: 100, unit: '%' }, { n: 'Delay', v: 15, min: 0, max: 100, unit: '%' }, { n: 'Warmth', v: 0, min: 0, max: 100, unit: '%' }, { n: 'Mix', v: 100, min: 0, max: 100, unit: '%' }];
      else if (/turnaround/i.test(cleanName)) d.params = [{ n: 'Wet', v: 80, min: 0, max: 100, unit: '%' }, { n: 'Energy', v: 50, min: 0, max: 100, unit: '%' }, { n: 'Mix', v: 100, min: 0, max: 100, unit: '%' }];
      else if (/tempo follower/i.test(cleanName)) d.params = [{ n: 'Sensitivity', v: 50, min: 0, max: 100, unit: '%' }, { n: 'Smoothing', v: 40, min: 0, max: 100, unit: '%' }];
      t.devices.push(d);
      HX.log(HX.mcp.connected && !isHx ? 'err' : 'mock', 'plugin_add_app_side ' + JSON.stringify({ id: t.id, name: d.name, appSide: d.appSide }));
      /* app-side devices are placeholders: no engine plug-in runs behind them yet, so say so instead of implying sound */
      HX.toast(HX.mcp.connected ? 'Added ' + d.name + ' to ' + t.name + ' (preview: not processing audio in Studio yet)' : 'Added ' + d.name + ' to ' + t.name, HX.mcp.connected ? 4200 : undefined);
      S.ui.bottom = 'devices'; HX.emit('devices', t.id); HX.emit('session-light');
      return;
    }
  }
  HX.activateBrowserItem = activate;
  HX.browserDeviceItems = function () {
    const out = [];
    const itemsMap = (HX.BROWSER && HX.BROWSER.items) || {};
    [['afx', 'Audio FX'], ['mfx', 'MIDI FX'], ['inst', 'Instruments'], ['hx', 'HypnoMix']].forEach(([k, label]) => {
      const arr = itemsMap[k];
      if (!Array.isArray(arr)) return;
      for (let i = 0; i < arr.length; i++) {
        const raw = arr[i];
        const it = typeof raw === 'string' ? { name: raw } : raw;
        if (!it || !it.name || it.off) continue;
        out.push({ k, label, item: it });
      }
    });
    return out;
  };

  /* ── a kit as an instrument: a drum track that plays a built-in kit from its notes ──
     The app writes the kit as a SoundFont file (POST /api/daw/sounds/kit); the engine's own soundfont player loads it.
     This needs three engine tools the released engine (0.2.0) does not have: instrument_set, sf2_load and, for a new
     track, track_add_midi. Until an engine lists them ready() is false and nothing here is offered. */
  const DK = (HX.drumKit = { pending: false });
  const hasTools = (...names) => HX.mcp.connected && names.every((n) => HX.mcp.tools.includes(n));
  DK.ready = () => hasTools('instrument_set', 'sf2_load');
  DK.canMake = () => DK.ready() && hasTools('track_add_midi');
  DK.isDrums = (t) => /(^|[^a-z])(drums?|kit|kick|snare|hats?|hi-?hat|claps?|perc(ussion)?|toms?|cymbals?|beat|808)([^a-z]|$)/i.test(t.name || '');
  DK.silent = (t) => !!(t && t.real && t.kind === 'midi' && !t.devices.length);
  /* the engine names what it made trackId and instrument.processorId (older ones: track_id, processor_id) */
  const firstOf = (...ids) => { const id = ids.find((x) => x != null && x !== ''); return id == null ? undefined : String(id); };
  const procId = (r) => {
    const i = (r && r.instrument) || {}, id = firstOf(i.processorId, i.processor_id, r && r.processorId, r && r.processor_id);
    if (!id) throw new Error('the engine could not put the drum kit player on the track');
    return id;
  };
  const trackId = (r) => firstOf(r && r.trackId, r && r.track_id, r && r.track && r.track.id, r && r.id);
  /* the kit says { uri, name } of its player; the engine takes the uri alone */
  const playerOf = (k) => { const i = k.instrument; return String((i && typeof i === 'object' ? i.uri || i.pluginId || i.name : i) || ''); };
  /* an instrument or a new track is no step of the engine's undo list: js/engine_job.js makes it one of the page's */
  const asOne = async (label, work, o) => {
    if (HX.engineJob && HX.engineJob.around) return HX.engineJob.around(label, work, o);
    const got = await work();
    await (HX.reloadKeepingHistory ? HX.reloadKeepingHistory() : HX.loadFromEngine());
    return got;
  };
  /* give one silent MIDI track a kit (the Clean Kit unless one is named) */
  const give = async (t, kitId) => {
    const k = await HX.api.post('/api/daw/sounds/kit', kitId ? { id: kitId } : {});
    const r = await HX.mcp.call('instrument_set', { track_id: t.id, instrument: playerOf(k) });
    await HX.mcp.call('sf2_load', { track_id: t.id, processor_id: procId(r), path: k.path });
    return k;
  };
  /* `shown`: a person asked for it on a track of the open song: one Undo takes the kit off again */
  DK.give = async function (t, kitId, quiet, shown) {
    if (!DK.silent(t)) return false;
    if (!DK.ready()) { if (!quiet) HX.toast('A drum kit on a track waits for the next engine: this one cannot load instruments yet', 4600); return false; }
    if (HX.editBlocked && HX.editBlocked()) { if (!quiet) HX.toast(HX.editBlocked(), 3200); return false; }
    try {
      const k = shown ? await asOne('Drum kit on ' + t.name, () => give(t, kitId), { tracks: [t.id] }) : await give(t, kitId);
      if (!quiet) HX.toast(t.name + ' now plays the ' + k.name, 3600);
      return true;
    } catch (e) { HX.log('err', 'drum kit · ' + e.message); if (!quiet) HX.toast('No kit added: ' + e.message, 4200); return false; }
  };
  /* a click on a silent MIDI track's "no instrument" line (arrange.js) */
  DK.giveAndShow = (t) => DK.give(t, null, false, true);
  /* double-click on a kit in Drums: a new drum track that plays it */
  DK.newTrack = async function (it) {
    if (!DK.canMake()) return HX.toast('A drum track that plays a kit waits for the next engine', 4200);
    if (HX.editBlocked && HX.editBlocked()) return HX.toast(HX.editBlocked(), 3200);
    try {
      const k = await HX.api.post('/api/daw/sounds/kit', { id: it.id });
      await asOne('New drum track: ' + k.name, async () => {
        const r = await HX.mcp.call('track_add_midi', { name: k.name, instrument: playerOf(k) });
        await HX.mcp.call('sf2_load', { track_id: trackId(r), processor_id: procId(r), path: k.path });
      });
      const t = HX.allTracks().filter((x) => x && x.kind === 'midi' && String(x.name).startsWith(k.name)).pop();
      if (t && HX.select) HX.select(t.id);
      HX.toast('New drum track: ' + k.name + '. Draw notes on it and they play the kit.', 4600);
    } catch (e) { HX.log('err', 'drum kit · ' + e.message); HX.toast('No drum track: ' + e.message, 4200); }
  };
  /* after another program's project was imported and opened (app.js sets pending): its drum tracks came without their
     instrument, so each silent MIDI track named like drums gets the default kit, and the page says so */
  DK.afterImport = async function () {
    if (!DK.pending || !HX.mcp.connected) return;
    DK.pending = false;
    const drums = HX.allTracks().filter((t) => DK.silent(t) && DK.isDrums(t));
    if (!drums.length) return;
    if (!DK.ready()) {
      HX.toast('Imported drum track' + (drums.length > 1 ? 's ' : ' ') + drums.map((t) => t.name).join(', ') + ' left silent: this engine cannot load the default drum kit yet', 7000);
      return;
    }
    const got = [];
    for (const t of drums) if (await DK.give(t, null, true)) got.push(t.name);
    if (!got.length) return;
    await (HX.reloadKeepingHistory || HX.loadFromEngine)();
    HX.toast('Default kit (the original kit could not be loaded) added to ' + got.join(', ') + ': swap or remove it in Devices', 7000);
  };

  HX.on('session', () => { if (root) { SN.load(true); renderCats(); renderItems(); } DK.afterImport(); });
  HX.on('browser', () => root && (renderCats(), renderItems()));   /* the sounds or the engine's plug-in list arrived (live.js) */
  HX.on('plugins-refreshed', () => root && (renderCats(), renderItems()));
  HX.on('live', () => {
    if (HX.mcp && HX.mcp.connected) {
      if (root) refreshPlugins();
      checkNewPlugins();
    } else {
      checkedNewThisConn = false;
      if (root) refreshPlugins();
    }
  });
  HX.on('snapshots', () => { if (root) { renderCats(); if (cat === 'snaps') renderItems(); } });
  HX.on('emulator', () => { if (root) { renderCats(); } });
  /* Tempo-synced disk preview keeps playing alongside Transport by default (previewStopOnPlay=false) */
  HX.on('transport', () => { if (HX.T && HX.T.playing && previewing && previewStopOnPlay) stopPreview(); });
  HX.showSnapshots = () => { cat = 'snaps'; renderCats(); renderItems(); };
})();
