/* HypnoDAW · VCA Faders, Multi-Track Fader Ganging & Gain-Stage Trim (v1.8.0)
   4 color-coded VCA master faders that apply relative dB offsets to any assigned
   tracks without bus rerouting, plus Mute/Solo gang and 1-click -6 dB headroom trim. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX || !HX.h) return;
  const h = HX.h;

  const state = {
    groups: [
      { id: 'vca1', name: 'VCA 1 · Drums',  color: '#ef4444', db: 0, muted: false, trackIds: [] },
      { id: 'vca2', name: 'VCA 2 · Bass',   color: '#f59e0b', db: 0, muted: false, trackIds: [] },
      { id: 'vca3', name: 'VCA 3 · Vocals', color: '#10b981', db: 0, muted: false, trackIds: [] },
      { id: 'vca4', name: 'VCA 4 · Synths', color: '#3b82f6', db: 0, muted: false, trackIds: [] },
    ],
  };

  let drawer = null;

  function nonMasterTracks() {
    const S = HX.S || {};
    return (HX.allTracks ? HX.allTracks() : (S.tracks || [])).filter(
      (t) => t && !t.isMaster && !t.isReturn && t.kind !== 'return' && t.type !== 'return'
    );
  }

  function storageKey() {
    const s = HX.S && HX.S.session;
    const id = (s && (s.id || s.path || s.name)) || 'default';
    return 'hx_vca_gang_' + String(id).toLowerCase().replace(/[^a-z0-9]+/g, '_');
  }

  function persistState() {
    try {
      localStorage.setItem(storageKey(), JSON.stringify(state.groups.map((g) => ({
        id: g.id, db: g.db, muted: g.muted, trackIds: g.trackIds,
      }))));
    } catch (_) {}
  }

  function restoreState() {
    try {
      const raw = localStorage.getItem(storageKey());
      const saved = raw ? JSON.parse(raw) : null;
      if (!Array.isArray(saved)) return;
      saved.forEach((sg) => {
        const g = state.groups.find((x) => x.id === sg.id);
        if (!g) return;
        if (Number.isFinite(sg.db)) g.db = sg.db;
        if (typeof sg.muted === 'boolean') g.muted = sg.muted;
        if (Array.isArray(sg.trackIds)) g.trackIds = sg.trackIds.slice();
      });
    } catch (_) {}
  }

  // Remember each track's base faderDb before VCA offset so clamp never causes return-to-0 drift
  const baseFaders = new Map(); // groupId -> Map(trackId -> baseFaderDb)
  const preVcaMutes = new Map(); // groupId -> Map(trackId -> boolean)

  const dragBefore = new Map(); // groupId -> Map(trackId -> faderDb before the slider drag began)

  /* a fader already below -60 dB (the engine reads -inf as -193) stays where it is relative to the VCA: never raised to -60 */
  function clampFader(base, offset) {
    const lo = Math.min(-60, base);
    return Math.max(lo, Math.min(12, +(base + offset).toFixed(2)));
  }

  /* opts.live: a slider drag — move the faders live (no undo entry, throttled engine sends) and remember where they
     started; without it: one undoable commit for every assigned track (before = where the drag began) */
  function applyVcaLevel(group, nextVcaDb, opts) {
    if (!group || !Number.isFinite(nextVcaDb)) return 0;
    const live = !!(opts && opts.live) && typeof HX.live === 'function';
    const tracks = nonMasterTracks();
    const idSet = new Set(group.trackIds);
    if (!baseFaders.has(group.id)) baseFaders.set(group.id, new Map());
    const bases = baseFaders.get(group.id);
    let starts = dragBefore.get(group.id);
    if (live && !starts) { starts = new Map(); dragBefore.set(group.id, starts); }
    const ops = [];
    let moved = 0;
    tracks.forEach((tr) => {
      if (!idSet.has(tr.id)) return;
      const curDb = Number.isFinite(tr.faderDb) ? tr.faderDb : 0;
      if (!bases.has(tr.id)) bases.set(tr.id, curDb - group.db);
      const target = clampFader(bases.get(tr.id), nextVcaDb);
      const op = { trackId: tr.id, param: 'fader' };
      if (live) {
        if (!starts.has(tr.id)) starts.set(tr.id, curDb);
        HX.live(op, target);
      } else {
        const before = starts && starts.has(tr.id) ? starts.get(tr.id) : curDb;
        ops.push(Object.assign(op, { before, after: target, name: tr.name }));
      }
      moved++;
    });
    group.db = nextVcaDb;
    if (live) return moved;
    dragBefore.delete(group.id);
    if (ops.length) {
      const label = `${group.name} ${nextVcaDb >= 0 ? '+' : ''}${nextVcaDb.toFixed(1)} dB`;
      if (typeof HX.commit === 'function') {
        HX.commit(label, ops.map(({ name, ...o }) => o), 'you');
      } else if (typeof HX.edit === 'function') {
        ops.forEach((o) => HX.edit({ trackId: o.trackId, param: 'fader', before: o.before }, o.after, `${group.name} (${o.name})`));
      } else {
        ops.forEach((o) => { const tr = tracks.find((x) => x.id === o.trackId); if (tr) tr.faderDb = o.after; });
      }
    }
    if (Math.abs(nextVcaDb) < 1e-4) baseFaders.delete(group.id);
    persistState();
    return moved;
  }

  function toggleVcaMute(group) {
    const nextMuted = !group.muted;
    const tracks = nonMasterTracks();
    const idSet = new Set(group.trackIds);
    if (nextMuted) {
      const saved = new Map();
      tracks.forEach((tr) => {
        if (!idSet.has(tr.id)) return;
        saved.set(tr.id, !!tr.mute);
        if (!tr.mute && typeof HX.edit === 'function') {
          HX.edit({ trackId: tr.id, param: 'mute' }, true, `${group.name} Mute ${tr.name}`);
        } else if (!tr.mute) {
          tr.mute = true;
        }
      });
      preVcaMutes.set(group.id, saved);
    } else {
      const saved = preVcaMutes.get(group.id);
      tracks.forEach((tr) => {
        if (!idSet.has(tr.id)) return;
        const wasIndividuallyMuted = saved ? !!saved.get(tr.id) : false;
        if (!wasIndividuallyMuted && tr.mute) {
          if (typeof HX.edit === 'function') {
            HX.edit({ trackId: tr.id, param: 'mute' }, false, `${group.name} Unmute ${tr.name}`);
          } else {
            tr.mute = false;
          }
        }
      });
      preVcaMutes.delete(group.id);
    }
    group.muted = nextMuted;
    persistState();
    if (drawer && !drawer.hidden) render();
  }

  function autoAssignByTrackName() {
    const tracks = nonMasterTracks();
    state.groups.forEach((g) => { g.trackIds = []; baseFaders.delete(g.id); });
    tracks.forEach((tr) => {
      const n = String(tr.name || '').toLowerCase();
      if (/drum|kick|snare|hat|perc|kit|clap/.test(n)) state.groups[0].trackIds.push(tr.id);
      else if (/bass|sub|808/.test(n)) state.groups[1].trackIds.push(tr.id);
      else if (/vox|vocal|lead|harm|choir|sing/.test(n)) state.groups[2].trackIds.push(tr.id);
      else state.groups[3].trackIds.push(tr.id);
    });
    persistState();
    if (HX.toast) HX.toast('Auto-assigned tracks to VCA 1–4 by instrument role', 1800);
    if (drawer && !drawer.hidden) render();
  }

  function gainStageTrimAll(trimDb) {
    const delta = Number(trimDb) || -6;
    const tracks = nonMasterTracks();
    /* one undo step for the whole trim, and a fader at -inf stays at -inf (it was clamped UP to -60 dB before) */
    const ops = tracks.map((tr) => {
      const cur = Number.isFinite(tr.faderDb) ? tr.faderDb : 0;
      return { trackId: tr.id, param: 'fader', before: cur, after: clampFader(cur, delta), name: tr.name };
    });
    if (typeof HX.commit === 'function') {
      HX.commit(`Gain-stage ${tracks.length} tracks ${delta > 0 ? '+' : ''}${delta} dB`, ops.map(({ name, ...o }) => o), 'you');
    } else if (typeof HX.edit === 'function') {
      ops.forEach((o) => HX.edit({ trackId: o.trackId, param: 'fader' }, o.after, `Gain-stage ${o.name} ${delta} dB`));
    } else {
      ops.forEach((o) => { const tr = tracks.find((x) => x.id === o.trackId); if (tr) tr.faderDb = o.after; });
    }
    if (HX.toast) HX.toast(`Gain-staged ${tracks.length} tracks by ${delta > 0 ? '+' : ''}${delta} dB`, 2000);
  }

  function ensureDrawer() {
    if (drawer) return drawer;
    drawer = h('section.hx-vca-drawer', {
      id: 'vcaGangDrawer',
      role: 'region',
      'aria-label': 'VCA Faders and Gain Staging',
      hidden: true,
    });
    document.body.appendChild(drawer);
    return drawer;
  }

  function render() {
    const d = ensureDrawer();
    const tracks = nonMasterTracks();

    const head = h('div.hx-vca-head', null,
      h('span.hx-vca-title', null, 'VCA Faders & Gain Staging'),
      h('button.hx-vca-btn', { type: 'button', id: 'hxVcaAutoBtn', onclick: autoAssignByTrackName }, 'Auto-Assign'),
      h('button.hx-vca-btn', { type: 'button', id: 'hxVcaTrimBtn', title: 'Trim all tracks by -6 dB for mix headroom', onclick: () => gainStageTrimAll(-6) }, '-6 dB Headroom'),
      h('span.hx-vca-spacer'),
      h('button.hx-vca-btn', { type: 'button', id: 'hxVcaCloseBtn', 'aria-label': 'Close VCA Faders', onclick: close }, '✕'),
    );

    const strips = state.groups.map((g) => {
      const dbLbl = h('span.hx-vca-db', { id: 'hxVcaDb_' + g.id }, (g.db >= 0 ? '+' : '') + g.db.toFixed(1) + ' dB');
      const slider = h('input.hx-vca-slider', {
        id: 'hxVcaSlider_' + g.id,
        type: 'range', min: '-24', max: '12', step: '0.5', value: String(g.db),
        'aria-label': g.name + ' level',
        oninput: (e) => {
          const next = Number(e.target.value) || 0;
          dbLbl.textContent = (next >= 0 ? '+' : '') + next.toFixed(1) + ' dB';
          applyVcaLevel(g, next, { live: true });   /* live while dragging: no undo entry per pixel */
        },
        onchange: (e) => applyVcaLevel(g, Number(e.target.value) || 0),   /* release: one undoable step */
      });
      const trkList = h('div.hx-vca-tracks', null,
        ...tracks.map((tr) => {
          const checked = g.trackIds.includes(tr.id);
          const chk = h('input', {
            type: 'checkbox',
            checked,
            onchange: (e) => {
              if (e.target.checked) {
                if (!g.trackIds.includes(tr.id)) g.trackIds.push(tr.id);
              } else {
                g.trackIds = g.trackIds.filter((id) => id !== tr.id);
              }
              if (baseFaders.has(g.id)) baseFaders.get(g.id).delete(tr.id);
              persistState();   /* open() restores from storage: an unsaved tick was lost on the next open */
            },
          });
          return h('label.hx-vca-trk-chk', null, chk, h('span', null, tr.name || tr.id));
        }),
      );
      return h('div.hx-vca-strip', { style: { '--vca-col': g.color } },
        h('span.hx-vca-name', null, g.name),
        dbLbl,
        slider,
        h('div.hx-vca-actions', null,
          h('button.hx-vca-btn' + (g.muted ? '.on' : ''), { type: 'button', onclick: () => toggleVcaMute(g) }, 'Mute'),
          h('button.hx-vca-btn', {
            type: 'button',
            onclick: () => {
              slider.value = '0';
              dbLbl.textContent = '+0.0 dB';
              applyVcaLevel(g, 0);
            },
          }, '0 dB'),
        ),
        trkList,
      );
    });

    d.replaceChildren(head, h('div.hx-vca-grid', null, ...strips));
  }

  function open() {
    restoreState();
    const d = ensureDrawer();
    d.hidden = false;
    render();
  }

  function close() {
    if (drawer) drawer.hidden = true;
  }

  function toggle() {
    if (drawer && !drawer.hidden) close();
    else open();
  }

  function hasHigherModalOpen() {
    return !!document.querySelector('.overlay:not([hidden]), .hx-ss-overlay:not([hidden]), #cmdPaletteOverlay:not([hidden])');
  }

  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (e.key === 'Escape' && drawer && !drawer.hidden) {
      if (hasHigherModalOpen()) return;
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '') && !drawer.contains(t)) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
      return;
    }
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyG') {
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '')) return;
      e.preventDefault();
      toggle();
    }
  });

  HX.vcaGang = {
    open,
    close,
    toggle,
    isOpen: () => !!(drawer && !drawer.hidden),
    autoAssignByTrackName,
    gainStageTrimAll,
    applyVcaLevel,
    getState: () => state,
  };
})();
