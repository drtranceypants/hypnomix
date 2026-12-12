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
    return (HX.allTracks ? HX.allTracks() : (S.tracks || [])).filter((t) => t && !t.isMaster);
  }

  function applyVcaDelta(group, deltaDb) {
    if (!group || !Number.isFinite(deltaDb) || Math.abs(deltaDb) < 1e-4) return 0;
    const tracks = nonMasterTracks();
    const idSet = new Set(group.trackIds);
    let moved = 0;
    tracks.forEach((tr) => {
      if (!idSet.has(tr.id)) return;
      const cur = Number.isFinite(tr.gain) ? tr.gain : (Number.isFinite(tr.vol) ? tr.vol : 0);
      const next = Math.max(-60, Math.min(12, +(cur + deltaDb).toFixed(2)));
      if ('gain' in tr) tr.gain = next;
      if ('vol' in tr) tr.vol = next;
      if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
        HX.mcp.call('track_set_gain', { trackId: tr.id, gainDb: next }).catch(() => {});
      }
      moved++;
    });
    if (moved && HX.emit) HX.emit('session');
    return moved;
  }

  function toggleVcaMute(group) {
    group.muted = !group.muted;
    const tracks = nonMasterTracks();
    const idSet = new Set(group.trackIds);
    tracks.forEach((tr) => {
      if (!idSet.has(tr.id)) return;
      tr.mute = group.muted;
      if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
        HX.mcp.call('track_set_mute', { trackId: tr.id, mute: group.muted }).catch(() => {});
      }
    });
    if (HX.emit) HX.emit('session');
    if (drawer && !drawer.hidden) render();
  }

  function autoAssignByTrackName() {
    const tracks = nonMasterTracks();
    state.groups.forEach((g) => { g.trackIds = []; });
    tracks.forEach((tr) => {
      const n = String(tr.name || '').toLowerCase();
      if (/drum|kick|snare|hat|perc|kit|clap/.test(n)) state.groups[0].trackIds.push(tr.id);
      else if (/bass|sub|808/.test(n)) state.groups[1].trackIds.push(tr.id);
      else if (/vox|vocal|lead|harm|choir|sing/.test(n)) state.groups[2].trackIds.push(tr.id);
      else state.groups[3].trackIds.push(tr.id);
    });
    if (HX.toast) HX.toast('Auto-assigned tracks to VCA 1–4 by instrument role', 1800);
    if (drawer && !drawer.hidden) render();
  }

  function gainStageTrimAll(trimDb) {
    const delta = Number(trimDb) || -6;
    const tracks = nonMasterTracks();
    tracks.forEach((tr) => {
      const cur = Number.isFinite(tr.gain) ? tr.gain : (Number.isFinite(tr.vol) ? tr.vol : 0);
      const next = Math.max(-60, Math.min(12, +(cur + delta).toFixed(2)));
      if ('gain' in tr) tr.gain = next;
      if ('vol' in tr) tr.vol = next;
    });
    if (HX.emit) HX.emit('session');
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
          const delta = next - g.db;
          g.db = next;
          dbLbl.textContent = (g.db >= 0 ? '+' : '') + g.db.toFixed(1) + ' dB';
          applyVcaDelta(g, delta);
        },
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
              const delta = -g.db;
              g.db = 0;
              slider.value = '0';
              dbLbl.textContent = '+0.0 dB';
              applyVcaDelta(g, delta);
            },
          }, '0 dB'),
        ),
        trkList,
      );
    });

    d.replaceChildren(head, h('div.hx-vca-grid', null, ...strips));
  }

  function open() {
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
    if (e.key === 'Escape' && drawer && !drawer.hidden) {
      if (hasHigherModalOpen()) return;
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '') && !drawer.contains(t)) return;
      e.preventDefault();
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
    applyVcaDelta,
    getState: () => state,
  };
})();
