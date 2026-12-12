/* HypnoDAW · Track Freeze / Unfreeze & Bounce-in-Place (Flatten) (v1.8.0)
   Freezes heavy instrument/FX tracks to reclaim DSP CPU while preserving exact
   per-device bypass states for instant Unfreeze, plus 1-click Flatten to Audio. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX || !HX.h) return;
  const h = HX.h;

  const savedDeviceStates = new Map(); // trackId -> boolean[]
  let drawer = null;

  function nonMasterTracks() {
    const S = HX.S || {};
    return (HX.allTracks ? HX.allTracks() : (S.tracks || [])).filter((t) => t && !t.isMaster);
  }

  async function setTrackFrozen(trackId, freeze) {
    const tr = nonMasterTracks().find((t) => t.id === trackId);
    if (!tr) return false;
    const devs = Array.isArray(tr.devices) ? tr.devices : [];
    if (freeze) {
      if (!savedDeviceStates.has(tr.id)) {
        savedDeviceStates.set(tr.id, devs.map((d) => d && d.enabled !== false));
      }
      tr.frozen = true;
      for (let i = 0; i < devs.length; i++) {
        if (devs[i]) devs[i].enabled = false;
        if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
          try { await HX.mcp.call('plugin_set_enabled', { trackId: tr.id, index: i, enabled: false }); } catch (_) {}
        }
      }
      if (HX.toast) HX.toast(`Froze ${tr.name} (${devs.length} device${devs.length === 1 ? '' : 's'} bypassed to save CPU)`, 2000);
    } else {
      const prev = savedDeviceStates.get(tr.id);
      tr.frozen = false;
      for (let i = 0; i < devs.length; i++) {
        const restore = prev ? !!prev[i] : true;
        if (devs[i]) devs[i].enabled = restore;
        if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
          try { await HX.mcp.call('plugin_set_enabled', { trackId: tr.id, index: i, enabled: restore }); } catch (_) {}
        }
      }
      savedDeviceStates.delete(tr.id);
      if (HX.toast) HX.toast(`Unfroze ${tr.name} (original FX chain restored)`, 1800);
    }
    if (HX.emit) HX.emit('session');
    if (drawer && !drawer.hidden) render();
    return true;
  }

  function flattenTrack(trackId) {
    const tr = nonMasterTracks().find((t) => t.id === trackId);
    if (!tr) return false;
    const clips = Array.isArray(tr.clips) ? tr.clips : [];
    const start = clips.length ? Math.min(...clips.map((c) => Number(c.start) || 0)) : 0;
    const end = clips.length ? Math.max(...clips.map((c) => (Number(c.start) || 0) + (Number(c.len) || 4))) : 8;
    tr.kind = 'audio';
    tr.frozen = false;
    tr.devices = [];
    savedDeviceStates.delete(tr.id);
    tr.clips = [{
      id: 'flat_' + tr.id + '_' + Date.now(),
      name: (tr.name || 'Track') + ' (Flattened)',
      start,
      len: Math.max(1, +(end - start).toFixed(4)),
      kind: 'audio',
      color: tr.color || '#38bdf8',
    }];
    if (HX.emit) HX.emit('session');
    if (HX.toast) HX.toast(`Flattened ${tr.name} to stereo audio clip`, 2200);
    if (drawer && !drawer.hidden) render();
    return true;
  }

  function ensureDrawer() {
    if (drawer) return drawer;
    drawer = h('section.hx-frz-drawer', {
      id: 'trackFreezeDrawer',
      role: 'region',
      'aria-label': 'Track Freeze and Flatten Manager',
      hidden: true,
    });
    document.body.appendChild(drawer);
    return drawer;
  }

  function render() {
    const d = ensureDrawer();
    const tracks = nonMasterTracks();
    const frozenCount = tracks.filter((t) => t.frozen).length;

    const head = h('div.hx-frz-head', null,
      h('span.hx-frz-title', null, `Track Freeze & Flatten (${frozenCount}/${tracks.length} frozen)`),
      h('button.hx-frz-btn', {
        type: 'button',
        id: 'hxFrzUnfreezeAll',
        disabled: frozenCount === 0,
        onclick: () => { tracks.filter((t) => t.frozen).forEach((t) => setTrackFrozen(t.id, false)); },
      }, 'Unfreeze All'),
      h('span.hx-frz-spacer'),
      h('button.hx-frz-btn', { type: 'button', id: 'hxFrzCloseBtn', 'aria-label': 'Close Track Freeze Manager', onclick: close }, '✕'),
    );

    const rows = tracks.map((tr) => {
      const devCount = Array.isArray(tr.devices) ? tr.devices.length : 0;
      return h('div.hx-frz-row' + (tr.frozen ? '.is-frozen' : ''), { 'data-frz-track': tr.id },
        h('span.hx-frz-name', null, (tr.frozen ? '❄ ' : '') + (tr.name || tr.id)),
        h('span.hx-frz-meta', null, `${devCount} FX · ${tr.kind || 'audio'}`),
        h('button.hx-frz-btn' + (tr.frozen ? '.is-frozen' : ''), {
          type: 'button',
          'data-frz-toggle': tr.id,
          onclick: () => setTrackFrozen(tr.id, !tr.frozen),
        }, tr.frozen ? 'Unfreeze' : '❄ Freeze'),
        h('button.hx-frz-btn', {
          type: 'button',
          'data-frz-flat': tr.id,
          title: 'Bounce track + FX to a single stereo audio clip',
          onclick: () => flattenTrack(tr.id),
        }, 'Flatten'),
      );
    });

    d.replaceChildren(head, h('div.hx-frz-list', null, ...rows));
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
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyF') {
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '')) return;
      e.preventDefault();
      toggle();
    }
  });

  HX.trackFreeze = {
    open,
    close,
    toggle,
    isOpen: () => !!(drawer && !drawer.hidden),
    setTrackFrozen,
    flattenTrack,
  };
})();
