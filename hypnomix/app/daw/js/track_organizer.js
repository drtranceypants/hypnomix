/* HypnoDAW — Track Auto-Organizer & Session Hygiene Drawer (v1.8.0)
   Shortcut: ⌥⇧O · Menu: Options ▾ → Track Auto-Organizer & Hygiene…
   Detects instrument roles, auto-colors tracks via undoable HX.edit, and offers
   1-click Clear All Solos, Unmute All, and Disarm All session hygiene actions. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  const ROLES = [
    { role: 'Drums',  color: '#f43f5e', rx: /\b(drum|kick|snare|hat|hihat|clap|perc|tom|cym|oh|overhead|kit|808\s*kick)\b/i },
    { role: 'Bass',   color: '#f59e0b', rx: /\b(bass|808|sub|reese|low\s*end)\b/i },
    { role: 'Vocals', color: '#10b981', rx: /\b(vox|vocal|lead|harm|harmony|bgv|choir|sing|rap|adlib|speech|voice)\b/i },
    { role: 'Keys',   color: '#38bdf8', rx: /\b(key|keys|piano|rhodes|synth|pad|arp|organ|bell|pluck|chord|brass)\b/i },
    { role: 'Guitar', color: '#a855f7', rx: /\b(gtr|guitar|elec|acoustic|string|violin|cello|ukulele)\b/i },
    { role: 'FX/Bus', color: '#94a3b8', rx: /\b(fx|riser|sweep|rev|reverb|delay|aux|return|bus|send|amb)\b/i },
  ];

  const state = { open: false };
  let drawer = null;
  let listEl = null;

  function classifyTrack(tr) {
    const name = String((tr && tr.name) || '');
    if (tr && (tr.isReturn || tr.type === 'return' || tr.type === 'bus')) return { role: 'FX/Bus', color: '#94a3b8' };
    for (let i = 0; i < ROLES.length; i++) {
      if (ROLES[i].rx.test(name)) return { role: ROLES[i].role, color: ROLES[i].color };
    }
    return { role: 'Other', color: '#60a5fa' };
  }

  function editableTracks() {
    const all = HX.allTracks ? HX.allTracks() : ((HX.S && HX.S.tracks) || []);
    return all.filter((t) => t && !t.isMaster);
  }

  function autoColorAll() {
    const tracks = editableTracks();
    let changed = 0;
    tracks.forEach((tr) => {
      const { color } = classifyTrack(tr);
      if (tr.color !== color) {
        if (typeof HX.edit === 'function') HX.edit({ trackId: tr.id, param: 'color' }, color, 'Auto-color ' + tr.name);
        else tr.color = color;
        changed++;
      }
    });
    if (HX.toast) HX.toast(changed ? 'Auto-colored ' + changed + ' track' + (changed === 1 ? '' : 's') + ' by role' : 'All tracks already role-colored', 2000);
    render();
  }

  function clearAllFlag(param, label) {
    const tracks = editableTracks();
    let n = 0;
    tracks.forEach((tr) => {
      if (tr[param]) {
        if (typeof HX.edit === 'function') HX.edit({ trackId: tr.id, param }, false, label + ' · ' + tr.name);
        else tr[param] = false;
        n++;
      }
    });
    if (HX.toast) HX.toast(n ? label + ' (' + n + ' track' + (n === 1 ? '' : 's') + ')' : 'Nothing to clear', 1800);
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
    HX.on('session', () => { if (state.open) render(); });
    HX.on('session-light', () => { if (state.open) render(); });
  }

  document.addEventListener('keydown', (e) => {
    const t = e.target;
    const isTextEditable = t && (
      t.tagName === 'TEXTAREA' ||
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
