/* Hypnomix · FX Chains: a library of whole effect chains in the device rack's header (the "Chain Library" button).
   Browse the starter chains and your own, load one onto the selected track after its existing inserts, save this
   track's inserts as a new chain, export / import a chain bundle as a .json file. The backend is
   hypnomix/app/daw_chains.py (GET/POST /api/daw/fx-chains, DELETE /api/daw/fx-chains/<id>, /export, /import).
   Loading uses the rack's own engine calls: plugin_add_by_unique_id, then plugin_set_parameter_by_index_value. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;
  const CATS = ['vocal', 'drums', 'bass', 'keys', 'synth', 'guitar', 'bus', 'master', 'fx', 'other'];
  const cap = (s) => String(s || '').charAt(0).toUpperCase() + String(s || '').slice(1);
  const URL = '/api/daw/fx-chains';
  const st = { chains: [], scope: 'all', cat: 'all', q: '', busy: '', saving: false, err: '', mode: 'append', editing: '' };
  const loaded = new Map();   // trackId -> { name, items: [{index, name}], bypassed } : the chain last loaded on a track (for the A/B bypass)
  let lastFocus = null;
  const scan = { on: false, cancel: false };   // the engine's plug-in scan is running: loading waits for it instead of failing
  let pop = null, btn = null, listEl = null, footMsg = null, onDoc = null;

  const token = () => (window.HX_TOKEN && !/^__/.test(window.HX_TOKEN) ? window.HX_TOKEN : '');
  async function del(id) {
    const r = await fetch(URL + '/' + encodeURIComponent(id), { method: 'DELETE', headers: { 'X-Hypnomix': token() } });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'Could not delete the chain.');
    return j;
  }
  const api = () => HX.api;
  const sel = () => (HX.track && HX.S && HX.S.ui ? HX.track(HX.S.ui.trackId) : null);
  const engineOk = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
  const fmtOf = (uid) => {
    const p = ((HX.liveEngine && HX.liveEngine.plugins) || []).find((x) => x && x.uniqueId === uid);
    const t = String((p && (p.type || p.format)) || '').toLowerCase();
    return ['lv2', 'vst3', 'vst', 'au', 'clap', 'lua'].includes(t) ? t : (/^urn:/.test(uid) ? 'lv2' : 'unknown');
  };

  /* A malformed library reply (null, chains not an array, a chain without devices) used to throw inside
     shown()/card() on every redraw and leave the popover blank; overlapping refreshes (open + save) could
     also land out of order. Keep only well-formed chains, and only the newest reply. */
  let refreshSeq = 0, everLoaded = false;
  const cleanChains = (list) => (Array.isArray(list) ? list : [])
    .filter((c) => c && typeof c === 'object' && c.id != null)
    .map((c) => ({ ...c, name: String(c.name || 'Untitled chain'), category: CATS.includes(c.category) ? c.category : 'other',
      tags: Array.isArray(c.tags) ? c.tags : [], devices: (Array.isArray(c.devices) ? c.devices : []).filter((d) => d && typeof d === 'object') }));
  async function refresh() {
    const my = ++refreshSeq;
    try {
      const r = await api().get(URL);
      if (my !== refreshSeq) return;
      st.chains = cleanChains(r && r.chains); st.err = ''; everLoaded = true;
    } catch (e) { if (my !== refreshSeq) return; st.err = 'Could not load the chain library. Try again in a moment.'; }
    drawList();
  }

  /* ---------- load a chain onto the selected track ---------- */
  const call = (tool, args) => HX.mcp.call(tool, args, { quiet: true });
  const pluginsOf = async (t) => { const ti = await call('track_get_info', { id: String(t.id) }); return (ti && ti.plugins) || []; };
  const refreshRack = async () => { if (HX.liveEngine && HX.liveEngine.refresh) { try { await HX.liveEngine.refresh(); } catch (_e) { /* the next poll catches up */ } } };

  const SCAN_RE = /scan(ning)?\s+(is\s+)?in\s+progress|still\s+scanning/i;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  class ScanStopped extends Error {}
  /* plugin_add_by_unique_id, but while the engine's plug-in scan is running (it answers "Plug-in scan in progress")
     ask again every 2 s for up to 3 minutes; Cancel stops waiting. Never reported as a missing plug-in. */
  async function addWhenScanned(args) {
    const t0 = Date.now();
    for (;;) {
      let res = null, msg = '';
      try { res = await call('plugin_add_by_unique_id', args); } catch (e) { msg = String((e && e.message) || e); }
      if (!msg && res && typeof res === 'object' && res.error) msg = String(res.error);
      if (!SCAN_RE.test(msg)) { if (msg && res == null) throw new Error(msg); scan.on = false; renderScan(); return res; }
      if (!scan.on) { scan.on = true; scan.cancel = false; HX.toast('Your plug-ins are still being scanned \u2014 the chain will load when it finishes', 4000); }
      renderScan();
      if (scan.cancel || Date.now() - t0 > 180000) { scan.on = false; renderScan(); throw new ScanStopped(scan.cancel ? 'cancelled' : 'timeout'); }
      await sleep(2000);
    }
  }
  /* add devices after the track's existing inserts; returns [{index, name}] for the ones that landed, and how many did not */
  async function addDevices(t, devices) {
    const added = []; let skipped = 0, stopped = '';
    let known = new Set((await pluginsOf(t)).map((p) => p.index));
    for (const dv of devices) {
      try {
        const args = { id: String(t.id), uniqueId: String(dv.unique_id), enabled: !dv.bypassed };
        if (dv.format && dv.format !== 'unknown') args.type = dv.format;
        const res = await addWhenScanned(args);
        let pIdx = res && (res.pluginIndex ?? res.index ?? res.plugin_index);
        if (pIdx == null) {                      // the engine did not say: the new insert is the one the track did not have before
          const now = await pluginsOf(t);
          const fresh = now.filter((p) => !known.has(p.index));
          pIdx = fresh.length ? fresh[fresh.length - 1].index : null;
        }
        if (pIdx == null) { skipped++; continue; }
        known.add(Number(pIdx));
        added.push({ index: Number(pIdx), name: dv.name });
        const entries = Object.entries(dv.params || {}).filter(([, v]) => typeof v === 'number' || typeof v === 'boolean');
        if (entries.length) {
          const desc = await call('plugin_get_description', { id: String(t.id), pluginIndex: Number(pIdx) });
          const list = (desc && (desc.parameters || desc.params)) || [];
          const byName = new Map(list.map((q) => [String(q.label || q.name || '').toLowerCase(), q]));
          for (const [k, v] of entries) {
            const q = byName.get(k.toLowerCase());
            if (!q || q.isInput === false) continue;
            await call('plugin_set_parameter_by_index_value', { id: String(t.id), pluginIndex: Number(pIdx), parameterIndex: Number(q.index), value: typeof v === 'boolean' ? (v ? 1 : 0) : v }).catch(() => {});
          }
        }
      } catch (e) { if (e instanceof ScanStopped) { stopped = e.message; break; } skipped++; }
    }
    return { added, skipped, stopped };
  }
  async function removeIndices(t, items) {             // highest index first, so the rest keep their places
    for (const it of items.slice().sort((a, b) => b.index - a.index)) { try { await call('plugin_remove', { id: String(t.id), pluginIndex: it.index }); } catch (_e) { /* already gone */ } }
  }

  async function loadChain(c, track) {
    const t = track || sel();
    if (!t) { HX.toast('Select a track first'); return; }
    if (!c || !Array.isArray(c.devices)) { HX.toast('That chain has no devices to load'); return; }
    if (st.busy) { HX.toast('A chain is still loading \u2014 wait for it to finish', 2200); return; }   // two loads at once interleave inserts on the engine
    if (!engineOk() || t.real === false) { HX.toast('Open a session with the engine running to load a chain'); return; }
    const replace = st.mode === 'replace';
    st.busy = c.id; drawList();
    let result = null, before = null, added = [], skipped = 0, stopped = '';
    const doIt = async () => {
      if (replace) {
        before = (await captureTrack(t)).devices;                   // what Undo puts back
        const have = await pluginsOf(t);
        await removeIndices(t, have.map((p) => ({ index: p.index })));
      }
      const r = await addDevices(t, c.devices);
      added = r.added; skipped = r.skipped; stopped = r.stopped;
      loaded.set(String(t.id), { name: c.name, items: added, bypassed: false });
      await refreshRack(); renderBypass();
      return r;
    };
    const undo = async () => {
      await removeIndices(t, added);
      loaded.delete(String(t.id));
      if (replace && before && before.length) await addDevices(t, before);
      await refreshRack(); renderBypass();
    };
    try {
      if (HX.commitUndoable) result = await HX.commitUndoable((replace ? 'Replace inserts with chain “' : 'Load chain “') + c.name + '”', { do: doIt, undo, redo: doIt });
      else result = await doIt();
    } catch (e) { HX.toast((e && e.message) || 'Could not load the chain', 3000); }
    finally { st.busy = ''; scan.on = false; drawList(); renderBypass(); renderScan(); }
    if (stopped) HX.toast(stopped === 'cancelled' ? 'Stopped waiting for the plug-in scan. Load the chain again when it has finished.' : 'The plug-in scan is taking a long time. Load the chain again when it has finished.', 4200);
    if (stopped || (result == null && !added.length)) return;
    HX.toast(added.length ? ('Loaded “' + c.name + '” onto ' + t.name + (replace ? ' (replaced the old inserts)' : '') + (skipped ? ' (' + skipped + ' plug-in' + (skipped === 1 ? '' : 's') + ' not found)' : '') + ' · ⌘Z undoes it') : ('None of the plug-ins in “' + c.name + '” are installed here'), 3600);
  }

  /* A/B: switch the chain last loaded on this track off and on (the inserts stay) */
  async function toggleBypass() {
    const t = sel(); const rec = t && loaded.get(String(t.id));
    if (!rec || !engineOk()) return;
    try {
      const now = await pluginsOf(t);
      const ok = rec.items.every((it) => now.some((p) => p.index === it.index));
      if (!ok) { loaded.delete(String(t.id)); HX.toast('The inserts of that chain have changed, so it can no longer be bypassed here'); renderBypass(); return; }
      rec.bypassed = !rec.bypassed;
      for (const it of rec.items) await call('plugin_set_enabled', { id: String(t.id), pluginIndex: it.index, enabled: !rec.bypassed });
      await refreshRack();
      HX.toast(rec.bypassed ? '“' + rec.name + '” bypassed (A/B)' : '“' + rec.name + '” back on', 1800);
    } catch (e) { HX.toast((e && e.message) || 'Could not switch the chain', 3000); }
    renderBypass();
  }

  /* ---------- capture the selected track's inserts ---------- */
  async function captureTrack(t) {
    const out = []; let missing = 0;
    for (const d of (t.devices || [])) {
      if (!d || !d.real) continue;
      if (!d.loaded && HX.loadDeviceParams) { try { await HX.loadDeviceParams(t, d); } catch (_e) { /* best effort */ } }
      const uid = d.uid || d.uniqueId;
      if (!uid) { missing++; continue; }
      const params = {};
      (d.params || []).forEach((p) => { if (p && p.n && typeof p.v === 'number' && isFinite(p.v) && Object.keys(params).length < 256) params[String(p.n).slice(0, 96)] = p.v; });
      out.push({ name: d.name, unique_id: uid, format: fmtOf(uid), bypassed: !d.on, params });
    }
    return { devices: out, missing };
  }

  /* ---------- UI ---------- */
  const shown = () => {
    const q = st.q.toLowerCase().split(/\s+/).filter(Boolean);
    return st.chains.filter((c) => (st.scope === 'all' || (st.scope === 'builtin') === !!c.builtin)
      && (st.cat === 'all' || c.category === st.cat)
      && (!q.length || q.every((w) => (c.name + ' ' + (c.description || '') + ' ' + (c.tags || []).join(' ') + ' ' + c.category + ' ' + c.devices.map((d) => d.name).join(' ')).toLowerCase().includes(w))));
  };
  async function download(ids, filename) {
    const r = await api().post(URL + '/export', { ids });
    if (!r || !r.bundle) throw new Error('The export came back empty. Try again in a moment.');
    const url = URL_.createObjectURL(new Blob([JSON.stringify(r.bundle, null, 2)], { type: 'application/json' }));
    const a = h('a', { href: url, download: filename });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL_.revokeObjectURL(url), 2000);
  }
  const slug = (n) => String(n || 'chain').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'chain';
  function editForm(c) {
    const name = h('input.fxc-in', { type: 'text', maxlength: '80', 'aria-label': 'Chain name', value: c.name });
    const cat = h('select.fxc-sel', { 'aria-label': 'Category' }, ...CATS.map((x) => h('option', { value: x }, cap(x))));
    cat.value = c.category;
    const tags = h('input.fxc-in', { type: 'text', maxlength: '300', 'aria-label': 'Tags, separated by commas', placeholder: 'Tags, separated by commas', value: (c.tags || []).join(', ') });
    const desc = h('input.fxc-in', { type: 'text', maxlength: '400', 'aria-label': 'Description', placeholder: 'What it is for', value: c.description || '' });
    const msg = h('span.fxc-note', null, '');
    const go = h('button.btn.sm.primary', { type: 'button', onclick: async () => {
      if (!name.value.trim()) { msg.textContent = 'Give the chain a name.'; name.focus(); return; }
      go.disabled = true;
      try {
        await api().post(URL, { id: c.id, name: name.value.trim(), category: cat.value, tags: tags.value.split(',').map((x) => x.trim()).filter(Boolean), description: desc.value.trim(), devices: c.devices });
        st.editing = ''; lastFocus = { id: c.id, act: 'edit' }; await refresh();
      } catch (e) { msg.textContent = (e && e.message) || 'Could not save the changes.'; go.disabled = false; }
    } }, 'Save changes');
    const form = h('div.fxc-form', null, name, cat, tags, desc, go,
      h('button.btn.sm', { type: 'button', onclick: () => { st.editing = ''; lastFocus = { id: c.id, act: 'edit' }; drawList(); } }, 'Cancel'), msg);
    form.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.tagName === 'INPUT') { e.preventDefault(); go.click(); } });
    return form;
  }
  function card(c) {
    const busy = st.busy === c.id;
    const note = (act) => () => { lastFocus = { id: c.id, act }; };
    return h('article.fxc-card', { 'data-id': c.id },
      h('div.fxc-top', null,
        h('b.fxc-name', null, c.builtin ? h('span.fxc-lock', { 'aria-label': 'Built-in chain', title: 'Built-in: saving over it makes your own copy' }, '🔒') : null, c.name),
        h('span.fxc-cat', null, cap(c.category))),
      st.editing === c.id ? editForm(c) : [
        c.description ? h('p.fxc-desc', null, c.description) : null,
        h('ol.fxc-devs', null, ...c.devices.map((d) => h('li', { class: d.bypassed ? 'off' : '' }, d.name))),
        h('div.fxc-acts', null,
          h('button.btn.sm', { type: 'button', 'data-act': 'export', 'aria-label': 'Export ' + c.name, 'data-info': 'Download just this chain as a .json file',
            onclick: async () => { lastFocus = { id: c.id, act: 'export' }; try { await download([c.id], 'hypnomix-chain-' + slug(c.name) + '.json'); } catch (e) { HX.toast((e && e.message) || 'Could not export', 3000); } } }, 'Export'),
          c.builtin ? null : h('button.btn.sm', { type: 'button', 'data-act': 'edit', 'aria-label': 'Edit ' + c.name, onclick: () => { lastFocus = { id: c.id, act: 'edit' }; st.editing = c.id; drawList(); } }, 'Edit'),
          c.builtin ? null : h('button.btn.sm', { type: 'button', 'data-act': 'delete', 'aria-label': 'Delete ' + c.name,
            onclick: async () => {
              const yes = HX.confirm ? await HX.confirm('Delete “' + c.name + '”?', 'This chain is removed from your library. Tracks that already use it are not changed.', 'Delete') : true;
              if (!yes) return;
              try { await del(c.id); HX.toast('Deleted “' + c.name + '”'); lastFocus = null; await refresh(); } catch (e) { HX.toast(e.message, 3000); }
            } }, 'Delete'),
          h('button.btn.sm.primary', { type: 'button', disabled: busy || !!st.busy, 'data-act': 'load',
            'data-info': st.mode === 'replace' ? 'Replace the selected track\'s inserts with these devices (Undo brings them back)' : 'Add these devices after the selected track\'s inserts, with their settings',
            onclick: () => { note('load')(); loadChain(c); } }, busy ? 'Loading…' : 'Load'))]);
  }
  function drawList() {
    if (!listEl) return;
    listEl.replaceChildren();
    if (st.err) { listEl.append(h('p.fxc-empty', null, st.err)); return; }
    const rows = shown();
    if (!rows.length) { listEl.append(h('p.fxc-empty', null, st.chains.length ? 'No chains match. Clear the search or pick another category.' : (everLoaded ? 'No chains yet. Save this track\'s chain or import a .json bundle.' : 'Loading chains…'))); return; }
    rows.forEach((c) => listEl.append(card(c)));
    if (lastFocus) {                                  // a redraw must not drop the keyboard's place
      const el = listEl.querySelector('[data-id="' + lastFocus.id + '"] [data-act="' + lastFocus.act + '"]:not([disabled])') || listEl.querySelector('[data-id="' + lastFocus.id + '"] input, [data-id="' + lastFocus.id + '"] button');
      if (el && pop && pop.contains(document.activeElement) === false) el.focus();
      lastFocus = null;
    }
  }

  function saveForm() {
    const t = sel();
    if (!t) { st.saving = false; return h('span.fxc-note', null, 'Select a track first.'); }
    const name = h('input.fxc-in', { type: 'text', maxlength: '80', placeholder: 'Chain name', 'aria-label': 'Chain name', value: t ? t.name + ' chain' : '' });
    const cat = h('select.fxc-sel', { 'aria-label': 'Category' }, ...CATS.map((c) => h('option', { value: c }, cap(c))));
    const msg = h('span.fxc-note', null, '');
    const go = h('button.btn.sm.primary', { type: 'button', onclick: async () => {
      const nm = name.value.trim();
      if (!nm) { msg.textContent = 'Give the chain a name.'; name.focus(); return; }
      go.disabled = true; msg.textContent = 'Saving…';
      try {
        const cap_ = await captureTrack(t);
        if (!cap_.devices.length) { msg.textContent = 'This track has no plug-in inserts to save.'; go.disabled = false; return; }
        await api().post(URL, { name: nm, category: cat.value, tags: [cat.value], description: '', devices: cap_.devices });
        HX.toast('Saved “' + nm + '” (' + cap_.devices.length + ' device' + (cap_.devices.length === 1 ? '' : 's') + ')' + (cap_.missing ? ', ' + cap_.missing + ' skipped' : ''), 3000);
        st.saving = false; st.scope = 'all'; await refresh(); renderFoot();
      } catch (e) { msg.textContent = (e && e.message) || 'Could not save the chain.'; go.disabled = false; }
    } }, 'Save');
    const form = h('div.fxc-form', null, name, cat, go,
      h('button.btn.sm', { type: 'button', onclick: () => { st.saving = false; renderFoot(); const b = pop && pop.querySelector('[data-act=save]'); if (b) b.focus(); } }, 'Cancel'), msg);
    name.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); go.click(); } });
    setTimeout(() => { name.focus(); name.select(); }, 0);
    return form;
  }
  function renderFoot() {
    const foot = pop && pop.querySelector('.fxc-foot');
    if (!foot) return;
    foot.replaceChildren();
    if (st.saving) { foot.append(saveForm()); return; }
    const file = h('input', { type: 'file', accept: 'application/json,.json', hidden: true, 'aria-label': 'Chain file to import' });
    file.addEventListener('change', async () => {
      const f = file.files && file.files[0]; file.value = '';
      if (!f) return;
      try {
        const bundle = JSON.parse(await f.text());
        const r = await api().post(URL + '/import', { bundle });
        HX.toast('Imported ' + (r.imported || 0) + ' chain' + (r.imported === 1 ? '' : 's') + (r.skipped ? ', ' + r.skipped + ' skipped' : ''), 3000);
        await refresh();
      } catch (e) { HX.toast(e instanceof SyntaxError ? 'That file is not a chain bundle (.json)' : ((e && e.message) || 'Could not import that file'), 3200); }
    });
    const noTrack = !sel();
    foot.append(
      h('button.btn.sm.primary', { type: 'button', 'data-act': 'save', disabled: noTrack, 'aria-describedby': noTrack ? 'fxcHint' : null,
        'data-info': noTrack ? 'Select a track first' : 'Save the selected track\'s inserts as a new chain',
        onclick: () => { st.saving = true; renderFoot(); } }, 'Save this track\'s chain…'),
      h('button.btn.sm', { type: 'button', 'data-act': 'import', onclick: () => file.click() }, 'Import…'),
      h('button.btn.sm', { type: 'button', 'data-act': 'export-all', 'data-info': 'Download all your own chains as one .json file', onclick: async () => {
        try {
          const mine = st.chains.filter((c) => !c.builtin).map((c) => c.id);
          if (!mine.length) { HX.toast('You have no saved chains to export yet'); return; }
          await download(mine, 'hypnomix-fx-chains.json');
        } catch (e) { HX.toast((e && e.message) || 'Could not export', 3000); }
      } }, 'Export all'),
      ...(noTrack ? [h('span.fxc-note#fxcHint', null, 'Select a track to save its chain.')] : []),
      file);
  }
  function renderScan() {
    const box = pop && pop.querySelector('.fxc-scan');
    if (!box) return;
    box.replaceChildren();
    box.hidden = !scan.on;
    if (!scan.on) return;
    box.append(h('span.fxc-spin', { 'aria-hidden': 'true' }), h('span.fxc-scan-t', { role: 'status' }, 'Your plug-ins are still being scanned \u2014 the chain will load when it finishes.'),
      h('button.btn.sm', { type: 'button', 'data-act': 'cancel-scan', onclick: () => { scan.cancel = true; } }, 'Cancel'));
  }
  function renderBypass() {
    const box = pop && pop.querySelector('.fxc-ab');
    if (!box) return;
    box.replaceChildren();
    const t = sel(); const rec = t && loaded.get(String(t.id));
    if (!rec) return;
    box.append(h('span.fxc-ab-t', null, '“' + rec.name + '” on ' + t.name),
      h('button.btn.sm' + (rec.bypassed ? '' : '.primary'), { type: 'button', 'data-act': 'bypass', 'aria-pressed': String(!!rec.bypassed),
        'data-info': 'A/B: switch the loaded chain off and on to hear what it does', onclick: toggleBypass }, rec.bypassed ? 'Turn chain on' : 'Bypass chain'));
  }
  const URL_ = window.URL;
  function libIcon() {
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    ['width:12', 'height:12', 'viewBox:0 0 16 16', 'fill:none', 'stroke:currentColor', 'stroke-width:1.6', 'stroke-linecap:round', 'stroke-linejoin:round'].forEach((kv) => { const i = kv.indexOf(':'); svg.setAttribute(kv.slice(0, i), kv.slice(i + 1)); });
    ['M3 2.5v11M6.5 2.5v11', 'M10 3.4l3.4 9.6'].forEach((d) => { const pth = document.createElementNS(NS, 'path'); pth.setAttribute('d', d); svg.appendChild(pth); });
    const w = h('span.fxc-ico', { 'aria-hidden': 'true' }); w.appendChild(svg); return w;
  }

  function close() {
    if (!pop) return;
    pop.remove(); pop = null; listEl = null;
    document.removeEventListener('mousedown', onDoc, true);
    document.removeEventListener('keydown', onKey, true);
    if (btn) { btn.setAttribute('aria-pressed', 'false'); btn.classList.remove('on'); }
  }
  function onKey(e) {
    if (e.key !== 'Escape' || !pop) return;
    // A confirm dialog (Delete chain…) over the library owns Escape: this capture listener used to stop the
    // event before the dialog saw it, closing the library and leaving the dialog stuck open.
    const dlg = document.querySelector('.hx-confirm:not([hidden])');
    if (dlg && !pop.contains(dlg)) return;
    e.stopPropagation(); close(); if (btn && btn.isConnected) btn.focus();
  }
  function place() {
    if (!pop || !btn) return;
    if (!btn.isConnected) { const live = document.getElementById('btnFxChains'); if (live) btn = live; else return; }   // the rack re-rendered its header
    const r = btn.getBoundingClientRect();
    const w = Math.min(560, window.innerWidth - 16);
    pop.style.width = w + 'px';
    pop.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, r.right - w)) + 'px';
    const topClear = Math.max(0, ...Array.from(document.querySelectorAll('.appbar, .topbar, #transport')).map((e) => (e.getClientRects().length ? e.getBoundingClientRect().bottom : 0))) + 8;
    const room = r.top - topClear;                 // the rack is at the bottom: open upward, never over the menus and view tabs
    if (room > 260 || room > window.innerHeight - r.bottom) { pop.style.bottom = (window.innerHeight - r.top + 6) + 'px'; pop.style.top = 'auto'; pop.style.maxHeight = Math.max(220, Math.min(620, room - 6)) + 'px'; }
    else { pop.style.top = Math.max(topClear, r.bottom + 6) + 'px'; pop.style.bottom = 'auto'; pop.style.maxHeight = Math.max(220, Math.min(620, window.innerHeight - r.bottom - 14)) + 'px'; }
  }
  function open() {
    if (pop) { close(); return; }
    st.saving = false;
    const q = h('input.fxc-in', { type: 'search', placeholder: 'Search chains…', 'aria-label': 'Search chains', value: st.q });
    q.addEventListener('input', () => { st.q = q.value; drawList(); });
    const cat = h('select.fxc-sel', { 'aria-label': 'Category' }, h('option', { value: 'all' }, 'All categories'), ...CATS.map((c) => h('option', { value: c }, cap(c))));
    cat.value = st.cat;
    cat.addEventListener('change', () => { st.cat = cat.value; drawList(); });
    const seg = h('div.fxc-seg', { role: 'group', 'aria-label': 'Show' }, ...[['all', 'All'], ['builtin', 'Built-in'], ['mine', 'Mine']].map(([k, l]) =>
      h('button', { type: 'button', 'data-k': k, 'aria-pressed': String(st.scope === k), class: st.scope === k ? 'on' : '', onclick: (e) => {
        st.scope = k; seg.querySelectorAll('button').forEach((b) => { const on = b.dataset.k === k; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); }); drawList();
      } }, l)));
    const mseg = h('div.fxc-seg', { role: 'group', 'aria-label': 'When loading' }, ...[['append', 'Append'], ['replace', 'Replace']].map(([k, l]) =>
      h('button', { type: 'button', 'data-k': k, 'aria-pressed': String(st.mode === k), class: st.mode === k ? 'on' : '',
        'data-info': k === 'append' ? 'Load: add the chain after the track\'s existing inserts' : 'Load: remove the track\'s inserts first (Undo brings them back)',
        onclick: () => { st.mode = k; mseg.querySelectorAll('button').forEach((b) => { const on = b.dataset.k === k; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); }); drawList(); } }, l)));
    listEl = h('div.fxc-list');
    pop = h('div.fxc-pop', { role: 'dialog', 'aria-label': 'Chain Library' },
      h('div.fxc-head', null, h('b', null, 'Chain Library'), h('span.fxc-sub', null, 'Whole effect chains: load onto the selected track, or save your own'),
        h('button.fxc-x', { type: 'button', 'aria-label': 'Close', onclick: () => { close(); if (btn) btn.focus(); } }, '×')),
      h('div.fxc-bar', null, q, cat),
      h('div.fxc-bar.fxc-bar2', null, seg, h('span.fxc-lbl', null, 'Load:'), mseg),
      h('div.fxc-scan', { hidden: true }),
      h('div.fxc-ab'),
      listEl,
      h('div.fxc-foot'));
    document.body.append(pop);
    renderFoot(); renderBypass(); renderScan(); drawList(); place();
    btn.setAttribute('aria-pressed', 'true'); btn.classList.add('on');
    onDoc = (e) => { const tg = e.target; if (pop && !pop.contains(tg) && !(btn && btn.contains(tg)) && !(tg && typeof tg.closest === 'function' && tg.closest('.hx-confirm'))) close(); };
    document.addEventListener('mousedown', onDoc, true);
    document.addEventListener('keydown', onKey, true);
    refresh();
    setTimeout(() => q.focus(), 0);
  }
  window.addEventListener('resize', () => place());

  HX.fxChains = {
    makeButton() {
      btn = h('button.rack-chains-toggle.fxc-btn#btnFxChains' + (pop ? '.on' : ''), {
        type: 'button', 'aria-pressed': pop ? 'true' : 'false', 'aria-haspopup': 'dialog',
        'data-info': 'Chain Library: load a ready-made effect chain onto this track, or save and share your own',
        onclick: open,
      }, libIcon(), 'Chain Library');
      return btn;
    },
    open, close, load: loadChain,
  };
})();
