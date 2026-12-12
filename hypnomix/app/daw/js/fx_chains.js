/* Hypnomix · FX Chains: a library of whole effect chains in the device rack's header (the "FX Chains" button).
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
  const st = { chains: [], scope: 'all', cat: 'all', q: '', busy: '', saving: false, err: '' };
  let pop = null, btn = null, listEl = null, footMsg = null, onDoc = null;

  const token = () => (window.HX_TOKEN && !/^__/.test(window.HX_TOKEN) ? window.HX_TOKEN : '');
  async function del(id) {
    const r = await fetch(URL + '/' + encodeURIComponent(id), { method: 'DELETE', headers: { 'X-Hypnomix': token() } });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || 'Could not delete the chain.');
    return j;
  }
  const api = () => HX.api;
  const sel = () => HX.track && HX.track(HX.S.ui.trackId);
  const engineOk = () => !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
  const fmtOf = (uid) => {
    const p = ((HX.liveEngine && HX.liveEngine.plugins) || []).find((x) => x && x.uniqueId === uid);
    const t = String((p && (p.type || p.format)) || '').toLowerCase();
    return ['lv2', 'vst3', 'vst', 'au', 'clap', 'lua'].includes(t) ? t : (/^urn:/.test(uid) ? 'lv2' : 'unknown');
  };

  async function refresh() {
    try { const r = await api().get(URL); st.chains = r.chains || []; st.err = ''; }
    catch (e) { st.err = 'Could not load the chain library. Try again in a moment.'; }
    drawList();
  }

  /* ---------- load a chain onto the selected track ---------- */
  async function loadChain(c, track) {
    const t = track || sel();
    if (!t) { HX.toast('Select a track first'); return; }
    if (!engineOk() || t.real === false) { HX.toast('Open a session with the engine running to load a chain'); return; }
    let ok = 0, skipped = 0;
    st.busy = c.id; drawList();
    try {
      for (const dv of c.devices) {
        try {
          const args = { id: String(t.id), uniqueId: String(dv.unique_id), enabled: !dv.bypassed };
          if (dv.format && dv.format !== 'unknown') args.type = dv.format;
          const res = await HX.mcp.call('plugin_add_by_unique_id', args, { quiet: true });
          const pIdx = res && (res.pluginIndex ?? res.index ?? res.plugin_index);
          if (pIdx == null) { skipped++; continue; }
          ok++;
          const entries = Object.entries(dv.params || {}).filter(([, v]) => typeof v === 'number' || typeof v === 'boolean');
          if (entries.length) {
            const desc = await HX.mcp.call('plugin_get_description', { id: String(t.id), pluginIndex: Number(pIdx) }, { quiet: true });
            const list = (desc && (desc.parameters || desc.params)) || [];
            const byName = new Map(list.map((q) => [String(q.label || q.name || '').toLowerCase(), q]));
            for (const [k, v] of entries) {
              const q = byName.get(k.toLowerCase());
              if (!q || q.isInput === false) continue;
              await HX.mcp.call('plugin_set_parameter_by_index_value', { id: String(t.id), pluginIndex: Number(pIdx), parameterIndex: Number(q.index), value: typeof v === 'boolean' ? (v ? 1 : 0) : v }, { quiet: true }).catch(() => {});
            }
          }
        } catch (_e) { skipped++; }
      }
      if (HX.liveEngine && HX.liveEngine.refresh) await HX.liveEngine.refresh();
    } finally { st.busy = ''; drawList(); }
    HX.toast(ok ? ('Loaded “' + c.name + '” onto ' + t.name + (skipped ? ' (' + skipped + ' plug-in' + (skipped === 1 ? '' : 's') + ' not found)' : '')) : ('None of the plug-ins in “' + c.name + '” are installed here'), 3200);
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
  function card(c) {
    const busy = st.busy === c.id;
    return h('article.fxc-card', { 'data-id': c.id },
      h('div.fxc-top', null,
        h('b.fxc-name', null, c.builtin ? h('span.fxc-lock', { 'aria-label': 'Built-in chain', title: 'Built-in: saving over it makes your own copy' }, '🔒') : null, c.name),
        h('span.fxc-cat', null, cap(c.category))),
      c.description ? h('p.fxc-desc', null, c.description) : null,
      h('ol.fxc-devs', null, ...c.devices.map((d) => h('li', { class: d.bypassed ? 'off' : '' }, d.name))),
      h('div.fxc-acts', null,
        h('button.btn.sm.primary', { type: 'button', disabled: busy || !!st.busy, 'data-act': 'load',
          'data-info': 'Add these devices after the selected track\'s inserts, with their settings',
          onclick: () => loadChain(c) }, busy ? 'Loading…' : 'Load'),
        c.builtin ? null : h('button.btn.sm', { type: 'button', 'data-act': 'delete', 'aria-label': 'Delete ' + c.name,
          onclick: async () => {
            const yes = HX.confirm ? await HX.confirm('Delete “' + c.name + '”?', 'This chain is removed from your library. Tracks that already use it are not changed.', 'Delete') : true;
            if (!yes) return;
            try { await del(c.id); HX.toast('Deleted “' + c.name + '”'); await refresh(); } catch (e) { HX.toast(e.message, 3000); }
          } }, 'Delete')));
  }
  function drawList() {
    if (!listEl) return;
    listEl.replaceChildren();
    if (st.err) { listEl.append(h('p.fxc-empty', null, st.err)); return; }
    const rows = shown();
    if (!rows.length) { listEl.append(h('p.fxc-empty', null, st.chains.length ? 'No chains match. Clear the search or pick another category.' : 'Loading chains…')); return; }
    rows.forEach((c) => listEl.append(card(c)));
  }

  function saveForm() {
    const t = sel();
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
      h('button.btn.sm', { type: 'button', onclick: () => { st.saving = false; renderFoot(); } }, 'Cancel'), msg);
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
    foot.append(
      h('button.btn.sm.primary', { type: 'button', 'data-act': 'save', onclick: () => { st.saving = true; renderFoot(); } }, 'Save this track\'s chain…'),
      h('button.btn.sm', { type: 'button', 'data-act': 'import', onclick: () => file.click() }, 'Import…'),
      h('button.btn.sm', { type: 'button', 'data-act': 'export', 'data-info': 'Download all your own chains as one .json file', onclick: async () => {
        try {
          const mine = st.chains.filter((c) => !c.builtin).map((c) => c.id);
          if (!mine.length) { HX.toast('You have no saved chains to export yet'); return; }
          const r = await api().post(URL + '/export', { ids: mine });
          const url = URL_.createObjectURL(new Blob([JSON.stringify(r.bundle, null, 2)], { type: 'application/json' }));
          const a = h('a', { href: url, download: 'hypnomix-fx-chains.json' });
          document.body.append(a); a.click(); a.remove();
          setTimeout(() => URL_.revokeObjectURL(url), 2000);
        } catch (e) { HX.toast((e && e.message) || 'Could not export', 3000); }
      } }, 'Export'),
      file);
  }
  const URL_ = window.URL;

  function close() {
    if (!pop) return;
    pop.remove(); pop = null; listEl = null;
    document.removeEventListener('mousedown', onDoc, true);
    document.removeEventListener('keydown', onKey, true);
    if (btn) { btn.setAttribute('aria-pressed', 'false'); btn.classList.remove('on'); }
  }
  function onKey(e) { if (e.key === 'Escape' && pop) { e.stopPropagation(); close(); if (btn) btn.focus(); } }
  function place() {
    if (!pop || !btn) return;
    const r = btn.getBoundingClientRect();
    const w = Math.min(560, window.innerWidth - 16);
    pop.style.width = w + 'px';
    pop.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, r.right - w)) + 'px';
    const room = r.top - 8;                       // the rack is at the bottom: open upward when there is room
    if (room > 300 || room > window.innerHeight - r.bottom) { pop.style.bottom = (window.innerHeight - r.top + 6) + 'px'; pop.style.top = 'auto'; pop.style.maxHeight = Math.max(240, Math.min(600, room - 6)) + 'px'; }
    else { pop.style.top = (r.bottom + 6) + 'px'; pop.style.bottom = 'auto'; pop.style.maxHeight = Math.max(240, Math.min(600, window.innerHeight - r.bottom - 14)) + 'px'; }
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
    listEl = h('div.fxc-list');
    pop = h('div.fxc-pop', { role: 'dialog', 'aria-label': 'FX Chains' },
      h('div.fxc-head', null, h('b', null, 'FX Chains'), h('span.fxc-sub', null, 'Whole effect chains: load onto the selected track, or save your own'),
        h('button.fxc-x', { type: 'button', 'aria-label': 'Close', onclick: () => { close(); if (btn) btn.focus(); } }, '×')),
      h('div.fxc-bar', null, q, cat, seg),
      listEl,
      h('div.fxc-foot'));
    document.body.append(pop);
    renderFoot(); drawList(); place();
    btn.setAttribute('aria-pressed', 'true'); btn.classList.add('on');
    onDoc = (e) => { if (pop && !pop.contains(e.target) && !(btn && btn.contains(e.target)) && !e.target.closest('.hx-confirm')) close(); };
    document.addEventListener('mousedown', onDoc, true);
    document.addEventListener('keydown', onKey, true);
    refresh();
    setTimeout(() => q.focus(), 0);
  }
  window.addEventListener('resize', () => place());

  HX.fxChains = {
    makeButton() {
      btn = h('button.rack-chains-toggle.fxc-btn#btnFxChains', {
        type: 'button', 'aria-pressed': 'false', 'aria-haspopup': 'dialog',
        'data-info': 'FX Chains: load a ready-made effect chain onto this track, or save and share your own',
        onclick: open,
      }, 'FX Chains');
      return btn;
    },
    open, close, load: loadChain,
  };
})();
