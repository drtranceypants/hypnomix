/* HypnoDAW · Remix Mode Placeholder View (window.HX.remixView)
 * Provides a clean top-bar view target (#viewRemix) that automatically yields
 * to the full Remix Mode module once loaded.
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;

  function mount(host) {
    if (!host) return;
    if (HX.remixMode && typeof HX.remixMode.mount === 'function') {
      HX.remixMode.mount(host);
      return;
    }
    if (HX.remix && typeof HX.remix.mount === 'function') {
      HX.remix.mount(host);
      return;
    }
    if (host.dataset.remixMounted === 'custom') return;

    const card = h('div.hx-remix-ph-card', null,
      h('span.hx-remix-ph-badge', null, 'Remix Mode'),
      h('h2.hx-remix-ph-title', null, 'Remix Studio'),
      h('p.hx-remix-ph-desc', null,
        'Flip stems, build beat-aligned reverse swells, chop vocals, layer stereo canons, and arrange rapid remixes directly from your session.'),
      h('div.hx-remix-ph-actions', null,
        h('button.btn.sm.prim', {
          type: 'button',
          onclick: () => HX.setView && HX.setView('arrange'),
        }, 'Back to Arrange'),
        h('button.btn.sm', {
          type: 'button',
          onclick: () => HX.setView && HX.setView('dj'),
        }, 'Open DJ Mode'),
        h('button.btn.sm', {
          type: 'button',
          onclick: () => HX.modularPlugin && HX.modularPlugin.open({ mode: 'full' }),
        }, 'Open Modular Rack Plug-in')));

    host.replaceChildren(h('div.hx-remix-placeholder#hxRemixPlaceholder', null, card));
  }

  function unmount() {
    if (HX.remixMode && typeof HX.remixMode.unmount === 'function') {
      HX.remixMode.unmount();
    } else if (HX.remix && typeof HX.remix.unmount === 'function') {
      HX.remix.unmount();
    }
  }

  if (!HX.remixView) {
    HX.remixView = {
      mount,
      unmount,
      isPlaceholder: true,
    };
  }
})();
