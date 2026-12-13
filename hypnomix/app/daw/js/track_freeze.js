/* HypnoDAW · Track Freeze Manager (v1.8.0)
   Delegates directly to the real undoable HX.toggleFreeze(track) / HX.edit('frozen')
   pipeline so track headers, mixer strips, undo history, and the live audio engine
   stay 100% in sync (zero fake flatten or MIDI instrument silencing). */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX || !HX.h) return;
  const h = HX.h;

  let drawer = null;

  function freezableTracks() {
    const S = HX.S || {};
    return (HX.allTracks ? HX.allTracks() : (S.tracks || [])).filter(
      (t) => t && !t.isMaster && !t.isReturn && t.kind !== 'return' && t.type !== 'return'
    );
  }

  function toggleTrackFreeze(trackId) {
    const tr = freezableTracks().find((t) => t.id === trackId);
    if (!tr) return false;
    if (typeof HX.toggleFreeze === 'function') {
      HX.toggleFreeze(tr);
    } else if (typeof HX.edit === 'function') {
      const next = !tr.frozen;
      HX.edit({ trackId: tr.id, param: 'frozen' }, next, (next ? 'Freeze ' : 'Unfreeze ') + tr.name);
    } else {
      tr.frozen = !tr.frozen;
      if (HX.emit) HX.emit('session');
    }
    if (drawer && !drawer.hidden) render();
    return true;
  }

  function unfreezeAll() {
    freezableTracks().filter((t) => t.frozen).forEach((t) => toggleTrackFreeze(t.id));
  }

  function ensureDrawer() {
    if (drawer) return drawer;
    drawer = h('section.hx-frz-drawer', {
      id: 'trackFreezeDrawer',
      role: 'region',
      'aria-label': 'Track Freeze Manager',
      hidden: true,
    });
    document.body.appendChild(drawer);
    return drawer;
  }

  function render() {
    const d = ensureDrawer();
    const tracks = freezableTracks();
    const frozenCount = tracks.filter((t) => t.frozen).length;

    const head = h('div.hx-frz-head', null,
      h('span.hx-frz-title', null, `Track Freeze Manager (${frozenCount}/${tracks.length} frozen)`),
      h('button.hx-frz-btn', {
        type: 'button',
        id: 'hxFrzUnfreezeAll',
        disabled: frozenCount === 0,
        onclick: unfreezeAll,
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
          onclick: () => toggleTrackFreeze(tr.id),
        }, tr.frozen ? 'Unfreeze' : '❄ Freeze'),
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

  if (HX.on) {
    HX.on('session', () => { if (drawer && !drawer.hidden) render(); });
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
    toggleTrackFreeze,
    unfreezeAll,
  };
})();
