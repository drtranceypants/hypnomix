/* Hypnomix · Browser: categories and places on top, items below, a real audio preview strip at the bottom.
   Double-clicking an audio effect adds it to the selected track; audio files in Places can be previewed and dragged to a track. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  let root, list, cats, query = '', cat = 'afx', selItem = null;
  let places = [], placeFiles = {}, audioEl = null, previewing = null, prevBtn = null, prevName = null, prevMeta = null;

  const ICON = {
    sounds: 'M2 9c2-6 4 6 6 0s4 6 6 0', drums: 'M3 6h10v5H3zM3 6l2-3h6l2 3', inst: 'M2 4h12v8H2zM5 4v5M8 4v5M11 4v5', afx: 'M3 12V4M8 12V4M13 12V4M1.5 9h3M6.5 6h3M11.5 10h3',
    mfx: 'M4 12V5l8-2v7M4 12a1.5 1.5 0 1 1-1.5-1.5M12 10a1.5 1.5 0 1 1-1.5-1.5', plug: 'M5 2v4M11 2v4M3 6h10v3a5 5 0 0 1-10 0zM8 14v-1', clips: 'M2 4h12v8H2zM2 7h12',
    samples: 'M2 8h1l1-3 2 7 2-9 2 8 1-3h3', hx: 'M8 2a6 6 0 1 0 0 12A6 6 0 1 0 8 2zm0 3a3 3 0 1 0 0 6 3 3 0 1 0 0-6z', proj: 'M2 4h5l1 1.5h6V13H2z', snaps: 'M3 3h10v10H3zM6 3v10', user: 'M8 8a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM3 14c0-3 2.5-4.5 5-4.5s5 1.5 5 4.5',
    folder: 'M2 4h5l1 1.5h6V13H2z',
  };
  const svg = (k) => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 16 16'); const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', ICON[k] || ICON.folder); p.setAttribute('fill', 'none'); p.setAttribute('stroke', 'currentColor'); p.setAttribute('stroke-width', '1.3'); p.setAttribute('stroke-linejoin', 'round'); s.appendChild(p); return s; };

  function fmtDur(sec) {
    if (sec == null || !isFinite(sec)) return '';
    const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
    return m + ':' + (s < 10 ? '0' : '') + s;
  }
  function fmtMeta(it) {
    const parts = [];
    if (it.duration != null) parts.push(fmtDur(it.duration));
    if (it.sample_rate) parts.push((it.sample_rate % 1000 === 0 ? (it.sample_rate / 1000) : (it.sample_rate / 1000).toFixed(1)) + 'k');
    return parts.join(' · ');
  }

  function stopPreview() {
    if (audioEl) {
      try { audioEl.pause(); audioEl.currentTime = 0; } catch (e) {}
    }
    previewing = null;
    updatePreviewUI();
  }
  function playPreview(it) {
    if (!it || !it.place || !it.rel || !audioEl) return;
    if (previewing && previewing.place === it.place && previewing.rel === it.rel && !audioEl.paused) {
      stopPreview();
      return;
    }
    stopPreview();
    previewing = it;
    audioEl.src = '/api/daw/places/audio?place=' + encodeURIComponent(it.place) + '&file=' + encodeURIComponent(it.rel);
    updatePreviewUI();
    try {
      const p = audioEl.play();
      if (p && p.catch) p.catch(() => { previewing = null; updatePreviewUI(); });
    } catch (e) {
      previewing = null;
      updatePreviewUI();
    }
  }
  function updatePreviewUI() {
    if (!prevBtn) return;
    const active = previewing || (selItem && typeof selItem === 'object' && selItem.audio ? selItem : null);
    const playing = !!previewing;
    prevBtn.textContent = playing ? '■' : '▶';
    prevBtn.disabled = !active;
    prevBtn.setAttribute('aria-label', playing ? 'Stop preview' : 'Preview selected audio file');
    prevBtn.classList.toggle('on', playing);
    if (prevName) prevName.textContent = active ? active.name : 'No audio selected';
    if (prevMeta) prevMeta.textContent = active ? fmtMeta(active) : '';
  }
  HX.stopBrowserPreview = stopPreview;
  HX.browserPreviewing = () => !!previewing;

  /* a Browser file dropped on the arrangement (arrange.js): only a file the server listed in a Place is imported,
     never a path the drag data names (another page can put anything in a drag) */
  function listedFile(place, rel) {
    const st = placeFiles[place];
    return (st && st.files && st.files.find((f) => f.rel === rel)) || null;
  }
  HX.browserDropFile = function (dt) {
    let data = null;
    try { data = JSON.parse((dt && dt.getData('application/x-hypnomix-audio')) || 'null'); } catch (e) { return null; }
    return data && typeof data.place === 'string' && typeof data.rel === 'string' ? listedFile(data.place, data.rel) : null;
  };
  /* Enter on a focused file: import it onto the selected audio track at the playhead (or a new track), one undo step */
  HX.browserImport = async function (it) {
    if (!it || !it.audio) return null;
    if (!HX.mcp.connected) { HX.toast('Importing needs the engine: connect first', 3200); return null; }
    try {
      HX.toast('Importing ' + it.name + '…', 60000);
      const r = await HX.importAudio([it.path], { trackId: S.ui.trackId, beat: HX.pos() });
      const ok = (r && r.imported) || [];
      HX.toast(ok.length ? 'Imported ' + it.name : 'Nothing imported', 4200);
      return r;
    } catch (err) { HX.toast('Import failed: ' + err.message, 4200); return null; }
  };

  async function loadPlaces() {
    if (!HX.api || !HX.api.inApp) return;
    try {
      const r = await HX.api.get('/api/daw/places');
      places = (r && Array.isArray(r.places)) ? r.places : [];
      renderCats();
      if (cat.startsWith('place:')) {
        const pid = cat.slice(6);
        if (places.some((p) => p.id === pid)) loadPlaceFiles(pid);
        else { cat = 'afx'; renderCats(); renderItems(); }
      }
    } catch (e) {}
  }
  async function loadPlaceFiles(pid) {
    if (!HX.api || !HX.api.inApp) return;
    placeFiles[pid] = { loading: true, error: null, files: (placeFiles[pid] && placeFiles[pid].files) || [] };
    if (cat === 'place:' + pid) renderItems();
    try {
      const r = await HX.api.get('/api/daw/places/files?place=' + encodeURIComponent(pid));
      const files = (r && Array.isArray(r.files)) ? r.files.map((f) => Object.assign({}, f, { place: pid, audio: true })) : [];
      placeFiles[pid] = { loading: false, error: null, files, truncated: !!(r && r.truncated) };
    } catch (e) {
      placeFiles[pid] = { loading: false, error: e.message || 'Could not read folder', files: [] };
    }
    if (root) { renderCats(); if (cat === 'place:' + pid || query) renderItems(); }
  }
  function askAddPlace() {
    if (!HX.api || !HX.api.inApp) return HX.toast('Adding folders needs the HypnoMix app');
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
              places = (r && Array.isArray(r.places)) ? r.places : places;
              const added = places[places.length - 1];
              if (added) { cat = 'place:' + added.id; loadPlaceFiles(added.id); }
              renderCats(); renderItems();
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
      const r = await HX.api.post('/api/daw/places', { action: 'remove', id: p.id });
      places = (r && Array.isArray(r.places)) ? r.places : [];
      delete placeFiles[p.id];
      if (cat === 'place:' + p.id) cat = 'afx';
      renderCats(); renderItems();
    } catch (e) {
      HX.toast(e.message || 'Could not remove folder', 3200);
    }
  }

  HX.mountBrowser = function () {
    root = HX.$('#browser');
    root.innerHTML = '';
    const search = h('input', { placeholder: 'Search  ⌘F', 'data-info': 'Search the browser · ⌘F · Esc clears', oninput: (e) => { query = e.target.value.toLowerCase(); renderItems(); } });
    search.addEventListener('keydown', (e) => { if (e.key === 'Escape') { search.value = ''; query = ''; renderItems(); search.blur(); } });
    HX.browserSearch = search;
    cats = h('div.br-cats');
    list = h('div.br-items');
    audioEl = h('audio', { preload: 'none' });
    audioEl.addEventListener('ended', () => { previewing = null; updatePreviewUI(); });
    audioEl.addEventListener('error', () => { previewing = null; updatePreviewUI(); });
    prevBtn = h('button.br-prev-btn', {
      type: 'button', disabled: true, 'aria-label': 'Preview selected audio file',
      onclick: () => {
        if (previewing) stopPreview();
        else if (selItem && typeof selItem === 'object' && selItem.audio) playPreview(selItem);
      },
    }, '▶');
    prevName = h('span.br-prev-name', null, 'No audio selected');
    prevMeta = h('small.br-prev-meta');
    root.append(
      h('div.br-search', null, search),
      h('div.br-cols', null, cats, list),
      h('div.br-preview', { 'data-info': 'Audio preview · Esc or transport Play stops' }, prevBtn, prevName, prevMeta, audioEl)
    );
    renderCats(); renderItems(); updatePreviewUI();
    loadPlaces();
  };

  function renderCats() {
    cats.innerHTML = '';
    cats.append(h('div.br-group.label', null, 'Categories'));
    HX.BROWSER.cats.forEach((c) => cats.append(catRow(c)));
    cats.append(h('div.br-group.label', null, 'Places'));
    const staticPlaces = HX.api && HX.api.inApp
      ? HX.BROWSER.places.filter((c) => c.id !== 'proj' && c.id !== 'user')
      : HX.BROWSER.places;
    staticPlaces.forEach((c) => cats.append(catRow(c)));
    if (HX.api && HX.api.inApp) {
      places.forEach((p) => {
        const id = 'place:' + p.id;
        const st = placeFiles[p.id];
        const count = st && !st.loading ? String(st.files.length) : '';
        const rm = p.kind === 'user' ? h('button.br-place-rm', {
          type: 'button', 'aria-label': 'Remove ' + p.name, title: 'Remove folder from Places',
          onclick: (e) => { e.stopPropagation(); removePlace(p); },
        }, '×') : null;
        cats.append(h('div.br-cat' + (cat === id ? '.on' : ''), {
          tabIndex: 0, role: 'button',
          onclick: () => { cat = id; selItem = null; renderCats(); loadPlaceFiles(p.id); updatePreviewUI(); },
          onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); cat = id; selItem = null; renderCats(); loadPlaceFiles(p.id); updatePreviewUI(); } },
          'data-info': p.name + ' · ' + p.path,
        }, svg(p.kind === 'session' ? 'proj' : 'folder'), p.name, h('small', null, count), rm));
      });
      cats.append(h('button.br-cat.br-add-place', {
        type: 'button', onclick: askAddPlace,
        'data-info': 'Add a folder of audio files to Places',
      }, svg('folder'), 'Add folder…'));
    }
    /* the app's Store tab (hypnomix/app/store.js): free and open-source plug-ins, instruments, drum kits, sample packs */
    cats.append(h('div.br-cat', { onclick: () => HX.leavePage('/#store'), 'data-info': 'Store · get free plug-ins, instruments, drum kits and sample packs' }, svg('plug'), 'Store', h('small', null, '↗')));
  }
  function catRow(c) {
    const n = c.id === 'snaps' ? S.session.snapshots.length : c.n;
    return h('div.br-cat' + (cat === c.id ? '.on' : ''), { onclick: () => { cat = c.id; selItem = null; renderCats(); renderItems(); updatePreviewUI(); }, 'data-info': c.name }, svg(c.id), c.name, h('small', null, String(n)));
  }

  function items() {
    if (cat === 'snaps') return (S.session.snapshots || []).map((s) => ({ name: s.name, sub: s.current ? 'current' : (s.when || ''), snap: true, current: !!s.current, raw: s }));
    if (cat.startsWith('place:')) {
      const pid = cat.slice(6);
      const st = placeFiles[pid];
      return st ? st.files : [];
    }
    const raw = HX.BROWSER.items[cat] || [];
    return raw.map((n) => ({ name: n }));
  }
  function renderItems() {
    list.innerHTML = '';
    if (!query && cat.startsWith('place:')) {
      const st = placeFiles[cat.slice(6)];
      if (st && st.loading) { list.append(h('div.br-item', { style: { color: 'var(--tx3)' } }, 'Loading audio files…')); return; }
      if (st && st.error) { list.append(h('div.br-item', { style: { color: 'var(--tx3)' } }, st.error)); return; }
    }
    if (cat === 'snaps' && !query) {
      const bar = h('div.snap-bar', null,
        h('button.btn', { type: 'button', id: 'btnNewSnapshot', onclick: () => HX.newSnapshot && HX.newSnapshot(), 'data-info': 'Save a quick snapshot of the open session (session_quick_snapshot)' }, 'New snapshot'));
      list.append(bar);
    }
    let arr = items();
    if (query) {
      arr = [];
      Object.keys(HX.BROWSER.items).forEach((k) => HX.BROWSER.items[k].forEach((n) => { if ((n + ' ' + what(n)).toLowerCase().includes(query)) arr.push({ name: n, cat: k }); }));
      Object.keys(placeFiles).forEach((pid) => {
        const st = placeFiles[pid];
        if (!st || !st.files) return;
        st.files.forEach((f) => { if (f.name.toLowerCase().includes(query) || f.rel.toLowerCase().includes(query)) arr.push(Object.assign({}, f, { cat: 'place:' + pid })); });
      });
    }
    if (!arr.length) {
      const msg = cat.startsWith('place:') && !query ? 'No audio files in this folder'
        : (HX.mcp.connected && !query ? 'The engine lists nothing here yet' : 'No matches');
      list.append(h('div.br-item', { style: { color: 'var(--tx3)' } }, msg));
      return;
    }
    let lastCat = null;
    arr.forEach((it) => {
      if (it.cat && it.cat !== lastCat) {
        lastCat = it.cat;
        const p = it.cat.startsWith('place:') ? places.find((x) => 'place:' + x.id === it.cat) : null;
        const c = p || [...HX.BROWSER.cats, ...HX.BROWSER.places].find((c) => c.id === it.cat);
        list.append(h('div.br-item.folder', null, c ? c.name : it.cat));
      }
      const k = it.cat || cat;
      const isAudio = !!it.audio;
      const isSel = isAudio ? (selItem && typeof selItem === 'object' && selItem.place === it.place && selItem.rel === it.rel) : (selItem === it.name);
      const ico = h('i.ico' + (k === 'afx' || k === 'plug' || k === 'hx' ? '.fx' : '') + (it.snap ? '.snap' : '') + (isAudio ? '.audio' : ''));
      const sub = isAudio ? fmtMeta(it) : it.sub;
      const w = isAudio || it.snap ? '' : what(it.name);   /* a plug-in's 1 to 3 words; never for a file or a snapshot that shares a name */
      const playBtn = isAudio ? h('button.br-play', {
        type: 'button', 'aria-label': 'Preview ' + it.name,
        onclick: (e) => { e.stopPropagation(); selItem = it; playPreview(it); },
      }, previewing && previewing.place === it.place && previewing.rel === it.rel ? '■' : '▶') : null;
      const switchBtn = it.snap && !it.current
        ? h('button.snap-go', { type: 'button', onclick: (e) => { e.stopPropagation(); HX.switchSnapshot && HX.switchSnapshot(it.raw); }, 'data-info': 'Switch to snapshot ' + it.name }, 'Open')
        : null;
      const row = h('div.br-item' + (isSel ? '.sel' : '') + (it.current ? '.cur' : ''), {
        'data-info': hint(k, it),
        'aria-current': it.current ? 'true' : undefined,
        draggable: isAudio ? 'true' : undefined,
        tabIndex: isAudio ? 0 : undefined,
        role: isAudio ? 'button' : undefined,
        'aria-label': isAudio ? it.name + ' · Enter imports onto the selected track, Space previews' : undefined,
        onkeydown: isAudio ? (e) => {
          if (e.target !== row) return;
          if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); selItem = it; HX.browserImport(it); }
          else if (e.key === ' ') { e.preventDefault(); e.stopPropagation(); selItem = it; playPreview(it); }
        } : undefined,
      }, playBtn || ico, h('span.br-name', null, it.name), w ? h('span.what', null, w) : null, sub ? h('small', null, sub) : null, switchBtn);
      if (isAudio) {
        row.addEventListener('dragstart', (e) => {
          if (!e.dataTransfer) return;
          e.dataTransfer.effectAllowed = 'copy';
          e.dataTransfer.setData('application/x-hypnomix-audio', JSON.stringify({ path: it.path, name: it.name, place: it.place, rel: it.rel }));
        });
      }
      row.addEventListener('click', () => {
        selItem = isAudio ? it : it.name;
        HX.$$('.br-item', list).forEach((r) => r.classList.remove('sel'));
        row.classList.add('sel');
        updatePreviewUI();
      });
      row.addEventListener('dblclick', () => activate(k, it));
      list.append(row);
    });
    const st = !query && cat.startsWith('place:') ? placeFiles[cat.slice(6)] : null;
    if (st && st.truncated) list.append(h('div.br-item', { style: { color: 'var(--tx3)' } }, 'Showing the first ' + st.files.length + ' files: this folder is large'));
  }
  /* what a plug-in of the engine's list is, in 1 to 3 words ("room reverb"): shown next to its name, and searched */
  const what = (n) => (HX.liveEngine && HX.liveEngine.plugins && HX.liveEngine.whatFor(n)) || '';
  function hint(k, it) {
    if (it.audio) return it.name + (fmtMeta(it) ? ' · ' + fmtMeta(it) : '') + ' · drag onto a track to import (Enter: onto the selected track at the playhead), ▶ or Space to preview';
    const w = it.snap ? '' : what(it.name);
    if (w) return it.name + ' · ' + w + ' · double-click to add to the selected track';
    if (k === 'afx' || k === 'plug' && HX.mcp.connected || k === 'hx' && /^(hx|hypnomix) /i.test(it.name)) return it.name + ' · double-click to add to the selected track';
    if (it.name === 'Scan session…') return 'Run a HypnoMix scan and open Review';
    if (it.name === 'Vocal level check') return 'Ask the Assistant to check vocal levels';
    if (it.snap) return it.current ? 'Current snapshot · ' + it.name : 'Snapshot · ' + it.name + ' · double-click or press Open to switch';
    return it.name;
  }
  function activate(k, it) {
    if (it.audio) return playPreview(it);
    if (it.snap && it.raw) return HX.switchSnapshot && HX.switchSnapshot(it.raw);
    if (it.name === 'Scan session…') return HX.runScan();
    if (it.name === 'Vocal level check') return HX.assistantAsk('Check the vocal levels line to line');
    if (HX.liveEngine && HX.liveEngine.browserActivate(k, it)) return;
    if (k === 'afx' || (k === 'hx' && /^hx /.test(it.name))) {
      const t = HX.track(S.ui.trackId);
      const d = { id: 'd' + Date.now(), name: it.name.replace(/ \(.*\)$/, ''), kind: /EQ/.test(it.name) ? 'eq' : /Comp/.test(it.name) ? 'comp' : /Reverb/.test(it.name) ? 'reverb' : 'hx', on: true, params: [{ n: 'Amount', v: 50, min: 0, max: 100, unit: '%' }, { n: 'Mix', v: 100, min: 0, max: 100, unit: '%' }] };
      if (d.kind === 'eq') d.params = [{ n: 'Low', v: 0, min: -12, max: 12, unit: 'dB' }, { n: 'Lo-Mid', v: 0, min: -12, max: 12, unit: 'dB' }, { n: 'Hi-Mid', v: 0, min: -12, max: 12, unit: 'dB' }, { n: 'High', v: 0, min: -12, max: 12, unit: 'dB' }, { n: 'HPF', v: 20, min: 20, max: 400, unit: 'Hz', log: true }, { n: 'Output', v: 0, min: -12, max: 12, unit: 'dB' }];
      t.devices.push(d);
      HX.log(HX.mcp.connected ? 'err' : 'mock', 'plugin_add_by_plugin_id ' + JSON.stringify({ id: t.id, name: d.name }) + (HX.mcp.connected ? ' · not wired yet (needs a plug-in id from plugin_list_available)' : ''));
      HX.toast('Added ' + d.name + ' to ' + t.name);
      S.ui.bottom = 'devices'; HX.emit('devices'); HX.emit('session-light');
      return;
    }
  }

  HX.on('session', () => { if (root) { loadPlaces(); renderCats(); renderItems(); } });
  HX.on('browser', () => root && (renderCats(), renderItems()));
  HX.on('snapshots', () => { if (root) { renderCats(); if (cat === 'snaps') renderItems(); } });
  HX.on('transport', () => { if (HX.T && HX.T.playing && previewing) stopPreview(); });
  HX.showSnapshots = () => { cat = 'snaps'; renderCats(); renderItems(); };
})();
