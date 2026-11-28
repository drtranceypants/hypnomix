/* Hypnomix · Browser: categories and places on top, items below, a preview strip at the bottom.
   The "Plug-ins" section lists scanned plug-ins (plugin_list_available + plugin_scan_status + plugin_blocklist),
   grouped by format and category, with search, Rescan (plugin_rescan) and insert on double-click or drag onto a track (plugin_add). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  let root, list, cats, query = '', cat = 'afx', selItem = null, prevCv;
  let scannedPlugins = [], scanStatus = { scanning: false, scanned: 0, total: 0, current: '' }, scanTimer = null, rescanBusy = false;

  const ICON = {
    sounds: 'M2 9c2-6 4 6 6 0s4 6 6 0', drums: 'M3 6h10v5H3zM3 6l2-3h6l2 3', inst: 'M2 4h12v8H2zM5 4v5M8 4v5M11 4v5', afx: 'M3 12V4M8 12V4M13 12V4M1.5 9h3M6.5 6h3M11.5 10h3',
    mfx: 'M4 12V5l8-2v7M4 12a1.5 1.5 0 1 1-1.5-1.5M12 10a1.5 1.5 0 1 1-1.5-1.5', plug: 'M5 2v4M11 2v4M3 6h10v3a5 5 0 0 1-10 0zM8 14v-1', clips: 'M2 4h12v8H2zM2 7h12',
    samples: 'M2 8h1l1-3 2 7 2-9 2 8 1-3h3', hx: 'M8 2a6 6 0 1 0 0 12A6 6 0 1 0 8 2zm0 3a3 3 0 1 0 0 6 3 3 0 1 0 0-6z', proj: 'M2 4h5l1 1.5h6V13H2z', snaps: 'M3 3h10v10H3zM6 3v10', user: 'M8 8a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM3 14c0-3 2.5-4.5 5-4.5s5 1.5 5 4.5',
  };
  const svg = (k) => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 16 16'); s.innerHTML = '<path d="' + ICON[k] + '" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>'; return s; };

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

  function scheduleScanPoll() {
    clearTimeout(scanTimer);
    if (!hasTool('plugin_scan_status')) return;
    scanTimer = setTimeout(async () => {
      try {
        const st = await callPluginTool('plugin_scan_status', {});
        if (st) scanStatus = Object.assign({}, scanStatus, normScan(st), rescanBusy ? { scanning: true } : {});
        if (root && cat === 'plug') renderItems();
        if (scanStatus.scanning) scheduleScanPoll();
        else await refreshPlugins();
      } catch (e) { scanStatus.scanning = false; if (root && cat === 'plug') renderItems(); }
    }, 120);
  }

  async function rescanPlugins() {
    if (!hasTool('plugin_rescan') || scanStatus.scanning) return;
    try {
      /* the engine's plugin_rescan starts the scan and returns ({started: true}); scan_status then says scanning until it is done.
         Progress shows at once and the poll keeps going while scan_status says scanning */
      scanStatus = Object.assign({}, scanStatus, { scanning: true, scanned: 0, total: 0, current: '' });
      if (root) renderItems();
      rescanBusy = true;
      scheduleScanPoll();
      const r = await callPluginTool('plugin_rescan', {});
      rescanBusy = false;
      if (r && r.total) scanStatus.total = r.total;
      if (!(r && r.scanning)) { scanStatus.scanning = false; clearTimeout(scanTimer); await refreshPlugins(); }
    } catch (e) {
      rescanBusy = false; scanStatus.scanning = false; clearTimeout(scanTimer); if (root) renderItems();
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
      return;
    }
    try {
      await callPluginTool('plugin_add', { id: t.id, pluginId: p.pluginId, uniqueId: p.uniqueId, type: p.type, name: p.name });
      HX.log && HX.log('mock', 'plugin_add ' + JSON.stringify({ id: t.id, pluginId: p.pluginId }));
      HX.toast && HX.toast('Added ' + p.name + ' to ' + t.name);
      S.ui.bottom = 'devices'; HX.emit('devices'); HX.emit('session-light');
    } catch (e) {
      HX.toast && HX.toast('Could not add ' + p.name + ': ' + e.message, 3200);
    }
  }
  HX.insertPlugin = insertPlugin;
  HX.refreshBrowserPlugins = refreshPlugins;
  HX.rescanBrowserPlugins = rescanPlugins;

  HX.mountBrowser = function () {
    root = HX.$('#browser');
    root.innerHTML = '';
    const search = h('input', { placeholder: 'Search  ⌘F', 'data-info': 'Search the browser · ⌘F · Esc clears', oninput: (e) => { query = e.target.value.toLowerCase(); renderItems(); } });
    search.addEventListener('keydown', (e) => { if (e.key === 'Escape') { search.value = ''; query = ''; renderItems(); search.blur(); } });
    HX.browserSearch = search;
    cats = h('div.br-cats');
    list = h('div.br-items');
    prevCv = h('canvas');
    root.append(h('div.br-search', null, search), h('div.br-cols', null, cats, list), h('div.br-preview', { 'data-info': 'Preview of the selected item (mock)' }, h('span.label', null, 'Preview'), prevCv));
    renderCats(); renderItems();
    refreshPlugins();
  };

  function renderCats() {
    cats.innerHTML = '';
    cats.append(h('div.br-group.label', null, 'Categories'));
    HX.BROWSER.cats.forEach((c) => {
      if (c.id === 'plug' && !pluginsFeatureEnabled()) return;
      cats.append(catRow(c));
    });
    cats.append(h('div.br-group.label', null, 'Places'));
    HX.BROWSER.places.forEach((c) => cats.append(catRow(c)));
    // the app's Store tab (hypnomix/app/store.js): free and open-source plug-ins, instruments, drum kits, sample packs
    cats.append(h('div.br-cat', { onclick: () => HX.leavePage('/#store'), 'data-info': 'Store · get free plug-ins, instruments, drum kits and sample packs' }, svg('plug'), 'Store', h('small', null, '↗')));
  }
  function catRow(c) {
    const n = c.id === 'snaps' ? S.session.snapshots.length : c.id === 'plug' ? scannedPlugins.length : c.n;
    return h('div.br-cat' + (cat === c.id ? '.on' : ''), { 'data-cat': c.id, onclick: () => { cat = c.id; selItem = null; renderCats(); renderItems(); }, 'data-info': c.name }, svg(c.id), c.name, h('small', null, String(n)));
  }

  function items() {
    if (cat === 'snaps') return S.session.snapshots.map((s) => ({ name: s.name, sub: s.when, snap: true }));
    const raw = HX.BROWSER.items[cat] || [];
    return raw.map((n) => ({ name: n }));
  }

  function renderPluginsSection() {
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
    list.append(bar);
    if (scanStatus.scanning) {
      const prog = h('div.br-plug-prog', null, h('i', { style: { width: pct + '%' } }));
      list.append(prog);
    }
    const filtered = scannedPlugins.filter((p) => {
      if (!query) return true;
      return (p.name || '').toLowerCase().includes(query)
        || (p.format || '').toLowerCase().includes(query)
        || (p.category || '').toLowerCase().includes(query)
        || (p.maker || '').toLowerCase().includes(query)
        || (p.reason || '').toLowerCase().includes(query);
    });
    if (!filtered.length) {
      list.append(h('div.br-item', { style: { color: 'var(--tx3)' } }, query ? 'No matching plug-ins' : 'No scanned plug-ins'));
      return;
    }
    const byFormat = new Map();
    filtered.forEach((p) => {
      const fmt = p.format || 'Other';
      const c = p.category || 'Other';
      if (!byFormat.has(fmt)) byFormat.set(fmt, new Map());
      const byCat = byFormat.get(fmt);
      if (!byCat.has(c)) byCat.set(c, []);
      byCat.get(c).push(p);
    });
    Array.from(byFormat.keys()).sort().forEach((fmt) => {
      list.append(h('div.br-item.folder', { 'data-format': fmt }, fmt));
      const byCat = byFormat.get(fmt);
      Array.from(byCat.keys()).sort().forEach((cName) => {
        list.append(h('div.br-item.subcat', { 'data-category': cName }, cName));
        byCat.get(cName).slice().sort((a, b) => a.name.localeCompare(b.name)).forEach((p) => {
          const bad = p.status === 'failed' || p.status === 'blocklisted';
          const reason = p.reason || (p.status === 'failed' ? 'Scan failed' : p.status === 'blocklisted' ? 'Blocklisted' : '');
          const info = bad ? p.name + ' · ' + reason : p.name + ' (' + fmt + ' · ' + cName + ') · double-click or drag onto a track';
          const row = h('div.br-item' + (selItem === p.pluginId ? '.sel' : '') + (bad ? '.plugin-bad' : ''), {
            draggable: bad ? 'false' : 'true',
            tabindex: bad ? '-1' : '0',
            title: bad ? reason : info,
            'data-plugin-id': p.pluginId,
            'data-status': p.status || 'ok',
            'data-info': info,
          }, h('i.ico.fx'), p.name, bad ? h('small.br-reason', null, reason) : null);
          row.addEventListener('click', () => {
            selItem = p.pluginId;
            HX.$$('.br-item', list).forEach((r) => r.classList.remove('sel'));
            row.classList.add('sel');
            drawPreview(p.name);
          });
          row.addEventListener('dblclick', () => insertPlugin(null, p));
          row.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); insertPlugin(null, p); } });
          if (!bad) {
            row.addEventListener('dragstart', (e) => {
              HX._dragPlugin = p;
              if (e.dataTransfer) {
                e.dataTransfer.effectAllowed = 'copy';
                e.dataTransfer.setData('application/x-hypnomix-plugin', JSON.stringify(p));
                e.dataTransfer.setData('text/plain', p.name);
              }
            });
            row.addEventListener('dragend', () => { HX._dragPlugin = null; });
          }
          list.append(row);
        });
      });
    });
  }

  function renderItems() {
    list.innerHTML = '';
    if (cat === 'plug' && pluginsFeatureEnabled()) return renderPluginsSection();
    let arr = items();
    if (query) {
      // search everything when typing, grouped by category
      arr = [];
      Object.keys(HX.BROWSER.items).forEach((k) => {
        if (k === 'plug') return;
        HX.BROWSER.items[k].forEach((n) => { if (n.toLowerCase().includes(query)) arr.push({ name: n, cat: k }); });
      });
      if (pluginsFeatureEnabled()) {
        scannedPlugins.forEach((p) => {
          if ((p.name || '').toLowerCase().includes(query) || (p.format || '').toLowerCase().includes(query) || (p.category || '').toLowerCase().includes(query)) {
            arr.push({ name: p.name, cat: 'plug', plugin: p, sub: p.status === 'failed' || p.status === 'blocklisted' ? (p.reason || p.status) : p.format });
          }
        });
      }
    }
    if (!arr.length) list.append(h('div.br-item', { style: { color: 'var(--tx3)' } }, HX.mcp.connected && !query ? 'The engine lists nothing here yet' : 'No matches'));
    let lastCat = null;
    arr.forEach((it) => {
      if (it.cat && it.cat !== lastCat) { lastCat = it.cat; const c = [...HX.BROWSER.cats, ...HX.BROWSER.places].find((c) => c.id === it.cat); list.append(h('div.br-item.folder', null, c ? c.name : it.cat)); }
      const k = it.cat || cat;
      const bad = it.plugin && (it.plugin.status === 'failed' || it.plugin.status === 'blocklisted');
      const ico = h('i.ico' + (k === 'afx' || k === 'plug' || k === 'hx' ? '.fx' : '') + (it.snap ? '.snap' : ''));
      const row = h('div.br-item' + (selItem === it.name ? '.sel' : '') + (bad ? '.plugin-bad' : ''), { 'data-info': hint(k, it) }, ico, it.name, it.sub ? h('small' + (bad ? '.br-reason' : ''), null, it.sub) : null);
      row.addEventListener('click', () => { selItem = it.name; HX.$$('.br-item', list).forEach((r) => r.classList.remove('sel')); row.classList.add('sel'); drawPreview(it.name); });
      row.addEventListener('dblclick', () => (it.plugin ? insertPlugin(null, it.plugin) : activate(k, it)));
      list.append(row);
    });
  }
  function hint(k, it) {
    if (it.plugin) {
      const bad = it.plugin.status === 'failed' || it.plugin.status === 'blocklisted';
      return bad ? it.plugin.name + ' · ' + (it.plugin.reason || it.plugin.status) : it.plugin.name + ' · double-click to add to the selected track';
    }
    if (k === 'afx' || k === 'plug' && HX.mcp.connected || k === 'hx' && /^(hx|hypnomix) /i.test(it.name)) return it.name + ' · double-click to add to the selected track';
    if (it.name === 'Scan session…') return 'Run a HypnoMix scan and open Review';
    if (it.name === 'Vocal level check') return 'Ask the Assistant to check vocal levels';
    if (it.snap) return 'Snapshot · ' + it.sub;
    return it.name + ' · click to preview';
  }
  function activate(k, it) {
    if (it.name === 'Scan session…') return HX.runScan();
    if (it.name === 'Vocal level check') return HX.assistantAsk('Check the vocal levels line to line');
    if (HX.liveEngine && HX.liveEngine.browserActivate(k, it)) return; // a real plug-in from the engine's list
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
    drawPreview(it.name);
  }
  function drawPreview(name) {
    const w = prevCv.clientWidth, hh = 18, ctx = HX.fitCanvas(prevCv, w, hh);
    const rnd = HX.rng(HX.hash(name)); ctx.clearRect(0, 0, w, hh); ctx.fillStyle = HX.css('--tx2');
    for (let x = 0; x < w; x++) { const a = (0.2 + rnd() * 0.8) * Math.exp(-x / (w * 0.6)) * (hh / 2 - 1); ctx.fillRect(x, hh / 2 - a, 1, a * 2); }
  }

  HX.on('session', () => root && (renderCats(), renderItems()));
  HX.on('browser', () => root && refreshPlugins()); // the engine's plug-in list arrived (live.js)
  HX.on('live', () => root && refreshPlugins());
  HX.on('snapshots', () => { if (root) { renderCats(); if (cat === 'snaps') renderItems(); } });
  HX.showSnapshots = () => { cat = 'snaps'; renderCats(); renderItems(); };
})();
