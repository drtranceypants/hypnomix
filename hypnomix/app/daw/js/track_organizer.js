/* HypnoDAW — Track Auto-Organizer & Session Hygiene Drawer (v1.8.0)
   Shortcut: ⌥⇧O · Menu: Options ▾ → Track Auto-Organizer & Hygiene…
   Detects instrument roles, auto-colors tracks via undoable HX.edit, and offers
   1-click Clear All Solos, Unmute All, and Disarm All session hygiene actions. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  const ROLES = [
    { role: 'Drums',  color: '#f43f5e', rx: /\b(drums?|kicks?|snares?|hihats?|hats?|claps?|perc\w*|toms?|cym\w*|overheads?|kits?|808\s*kick)/i },
    { role: 'Bass',   color: '#f59e0b', rx: /\b(bass\w*|808s?|sub\s*bass|reese|low\s*end)/i },
    { role: 'Keys',   color: '#38bdf8', rx: /\b(keys?|pianos?|rhodes|synths?|pads?|arps?|organs?|bells?|plucks?|chords?|brass)/i },
    { role: 'Guitar', color: '#a855f7', rx: /\b(gtrs?|guitars?|elec\w*\s*gtr|acoustic\s*gtr|strings?|violins?|cellos?|ukuleles?)/i },
    { role: 'Vocals', color: '#10b981', rx: /\b(vox|vocals?|lead\s*vox|lead\s*vocals?|harm\w*|bgvs?|choirs?|sing\w*|rap\w*|adlibs?|speech|voices?)/i },
    { role: 'FX/Bus', color: '#94a3b8', rx: /\b(fx|risers?|sweeps?|reverbs?|delays?|aux\w*|returns?|bus\w*|sends?|amb\w*)/i },
  ];

  const PALETTES = {
    studio: { label: 'Studio Default', Drums: '#f43f5e', Bass: '#f59e0b', Vocals: '#10b981', Keys: '#38bdf8', Guitar: '#a855f7', 'FX/Bus': '#94a3b8', Other: '#60a5fa' },
    analog: { label: 'Warm Analog',    Drums: '#c85a3a', Bass: '#b4742a', Vocals: '#4d8b6f', Keys: '#5b7fa6', Guitar: '#8c5e8c', 'FX/Bus': '#8a8275', Other: '#9e6b4f' },
    neon:   { label: 'Neon Club',      Drums: '#ff2e88', Bass: '#ffb800', Vocals: '#00e5a8', Keys: '#00c8ff', Guitar: '#c06bff', 'FX/Bus': '#7c8ba1', Other: '#4f86ff' },
    pastel: { label: 'Pastel Lo-Fi',   Drums: '#e08d99', Bass: '#dfb476', Vocals: '#7dc3a5', Keys: '#7dbbe0', Guitar: '#b797d6', 'FX/Bus': '#9faab8', Other: '#89a8d6' },
  };

  const state = { open: false, palette: 'studio' };
  let drawer = null;
  let listEl = null;

  function classifyTrack(tr) {
    const pal = PALETTES[state.palette] || PALETTES.studio;
    const name = String((tr && tr.name) || '');
    if (tr && (tr.isReturn || tr.type === 'return' || tr.type === 'bus' || tr.kind === 'return')) return { role: 'FX/Bus', color: pal['FX/Bus'] };
    for (let i = 0; i < ROLES.length; i++) {
      if (ROLES[i].rx.test(name)) return { role: ROLES[i].role, color: pal[ROLES[i].role] || ROLES[i].color };
    }
    return { role: 'Other', color: pal.Other };
  }

  function editableTracks() {
    const all = HX.allTracks ? HX.allTracks() : ((HX.S && HX.S.tracks) || []);
    return all.filter((t) => t && !t.isMaster);
  }

  async function autoColorAll() {
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (HX.refuseEdit) HX.refuseEdit([]);
      return;
    }
    const tracks = editableTracks();
    const ops = [];
    tracks.forEach((tr) => {
      const { color } = classifyTrack(tr);
      if (tr.color !== color) {
        ops.push({ trackId: tr.id, param: 'color', before: tr.color, after: color });
      }
    });
    if (!ops.length) {
      if (HX.toast) HX.toast('All tracks already match ' + (PALETTES[state.palette] || PALETTES.studio).label, 1800);
      return;
    }
    if (typeof HX.commit === 'function') {
      let ok;
      try {
        ok = await HX.commit('Auto-color tracks (' + (PALETTES[state.palette] || PALETTES.studio).label + ')', ops, 'you');
      } catch (e) {
        /* an engine refusal used to reject unhandled with no message, leaving the drawer stale */
        if (HX.toast) HX.toast('Auto-color failed: ' + ((e && e.message) || e), 3200);
        render();
        return;
      }
      if (ok === false) return;
    } else if (typeof HX.edit === 'function') {
      ops.forEach((op) => HX.edit({ trackId: op.trackId, param: 'color' }, op.after));
    } else {
      ops.forEach((op) => { const tr = tracks.find((t) => t.id === op.trackId); if (tr) tr.color = op.after; });
    }
    if (HX.toast) HX.toast('Auto-colored ' + ops.length + ' track' + (ops.length === 1 ? '' : 's') + ' (⌘Z to undo)', 2000);
    render();
  }

  async function clearAllFlag(param, label) {
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (HX.refuseEdit) HX.refuseEdit([]);
      return;
    }
    const tracks = editableTracks();
    const ops = [];
    tracks.forEach((tr) => {
      if (tr[param]) {
        ops.push({ trackId: tr.id, param, before: true, after: false });
      }
    });
    if (!ops.length) {
      if (HX.toast) HX.toast('Nothing to clear', 1800);
      return;
    }
    if (typeof HX.commit === 'function') {
      let ok;
      try {
        ok = await HX.commit(label, ops, 'you');
      } catch (e) {
        if (HX.toast) HX.toast(label + ' failed: ' + ((e && e.message) || e), 3200);
        render();
        return;
      }
      if (ok === false) return;
    } else if (typeof HX.edit === 'function') {
      ops.forEach((op) => HX.edit({ trackId: op.trackId, param }, false));
    } else {
      ops.forEach((op) => { const tr = tracks.find((t) => t.id === op.trackId); if (tr) tr[param] = false; });
    }
    if (HX.toast) HX.toast(label + ' (' + ops.length + ' track' + (ops.length === 1 ? '' : 's') + ', ⌘Z to undo)', 1800);
    render();
  }

  function render() {
    if (!listEl) return;
    listEl.replaceChildren();
    const tracks = editableTracks();
    if (!tracks.length) {
      listEl.appendChild(h('div.hx-to-row', null, h('span'), h('span.hx-to-name', null, 'No tracks in session'), h('span'), h('span')));
      return;
    }
    tracks.forEach((tr) => {
      const info = classifyTrack(tr);
      const flags = [tr.solo ? 'S' : '', tr.mute ? 'M' : '', tr.arm ? 'R' : ''].filter(Boolean).join(' ') || '—';
      listEl.appendChild(h('div.hx-to-row', null,
        h('span.hx-to-swatch', { style: 'background:' + (tr.color || info.color) }),
        h('span.hx-to-name', { title: tr.name }, tr.name || 'Track'),
        h('span.hx-to-role', null, info.role),
        h('span.hx-to-flags', null, flags),
      ));
    });
  }

  function buildDrawer() {
    if (drawer) return drawer;
    listEl = h('div.hx-to-list#hxToList');
    drawer = h('aside.hx-to-drawer#hxTrackOrgDrawer', { role: 'region', 'aria-label': 'Track Auto-Organizer and Session Hygiene', hidden: true },
      h('div.hx-to-head', null,
        h('div.hx-to-title', null, 'Track Auto-Organizer & Hygiene', h('span.hx-to-badge', null, '⌥⇧O')),
        h('button.hx-to-close#hxToClose', { type: 'button', 'aria-label': 'Close Track Organizer', onclick: close }, '×'),
      ),
      h('div.hx-to-body', null,
        h('div.hx-to-actions', null,
          h('select.hx-to-btn#hxToPaletteSel', {
            'aria-label': 'Track color palette',
            onchange: (e) => { state.palette = e.target.value; render(); },
          }, ...Object.keys(PALETTES).map((k) => h('option', { value: k, selected: state.palette === k }, PALETTES[k].label))),
          h('button.hx-to-btn.primary#hxToAutoColorBtn', { type: 'button', onclick: autoColorAll }, 'Auto-Color by Role'),
          h('button.hx-to-btn#hxToClearSoloBtn', { type: 'button', onclick: () => clearAllFlag('solo', 'Clear All Solos') }, 'Clear Solos'),
          h('button.hx-to-btn#hxToClearMuteBtn', { type: 'button', onclick: () => clearAllFlag('mute', 'Unmute All') }, 'Unmute All'),
          h('button.hx-to-btn#hxToClearArmBtn', { type: 'button', onclick: () => clearAllFlag('arm', 'Disarm All') }, 'Disarm All'),
        ),
        listEl,
      ),
    );
    document.body.appendChild(drawer);
    render();
    return drawer;
  }

  function open() {
    buildDrawer();
    render();
    state.open = true;
    drawer.hidden = false;
  }

  function close() {
    state.open = false;
    if (drawer) drawer.hidden = true;
  }

  function toggle() {
    if (state.open) close(); else open();
  }

  if (typeof HX.on === 'function') {
    /* 'param' fires on every fader tick: one rebuild per frame instead of one per event */
    let renderQueued = false;
    const safeRender = () => {
      if (!state.open || renderQueued) return;
      renderQueued = true;
      const run = () => { renderQueued = false; if (state.open) render(); };
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run); else setTimeout(run, 16);
    };
    HX.on('session', safeRender);
    HX.on('session-light', safeRender);
    HX.on('param', safeRender);
    HX.on('history', safeRender);
  }

  document.addEventListener('keydown', (e) => {
    const t = e.target;
    const isTextEditable = t && (
      t.tagName === 'TEXTAREA' ||
      t.tagName === 'SELECT' ||
      t.isContentEditable ||
      (t.tagName === 'INPUT' && !/^(range|checkbox|radio|button)$/i.test(t.type || ''))
    );
    if (e.key === 'Escape' && state.open && !isTextEditable) {
      if (HX.modalOpen && HX.modalOpen()) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
      return;
    }
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (!e.metaKey && !e.ctrlKey && e.altKey && e.shiftKey && e.code === 'KeyO' && !isTextEditable) {
      e.preventDefault();
      toggle();
    }
  });

  function wireMenu() {
    const btn = document.getElementById('btnOptTrackOrg');
    if (btn && !btn.dataset.hxWired) {
      btn.dataset.hxWired = '1';
      btn.addEventListener('click', () => {
        if (HX.closeTopMenus) HX.closeTopMenus();
        toggle();
      });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenu);
  else wireMenu();

  HX.trackOrganizer = { open, close, toggle, classifyTrack, autoColorAll, isOpen: () => state.open };
})();
