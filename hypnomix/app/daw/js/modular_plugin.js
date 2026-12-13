/* HypnoDAW · Modular Rack Standard Plug-in Shell (window.HX.modularPlugin)
 * Opens the 10-module Eurorack synth as a standard plug-in window that defaults to
 * full-screen and can be dragged down (or toggled) to occupy the lower half of the screen.
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;

  const state = {
    open: false,
    mode: 'full', // 'full' | 'half' | 'custom'
    customTopPx: null,
  };

  let shellEl = null;
  let bodyEl = null;
  let toggleBtn = null;

  function topbarHeight() {
    const tb = document.querySelector('.topbar');
    if (tb) {
      const r = tb.getBoundingClientRect();
      if (r && r.height >= 28 && r.height <= 96) return Math.round(r.height);
    }
    return 46;
  }

  let inApplyGeometry = false;

  function applyGeometry(fromResize) {
    if (!shellEl || inApplyGeometry) return;
    inApplyGeometry = true;
    try {
      shellEl.classList.toggle('mode-half', state.mode === 'half');
      if (state.mode === 'full') {
        shellEl.style.top = topbarHeight() + 'px';
      } else if (state.mode === 'half') {
        shellEl.style.top = Math.round(window.innerHeight * 0.5) + 'px';
      } else if (Number.isFinite(state.customTopPx)) {
        const minTop = topbarHeight();
        const maxTop = Math.max(minTop + 120, Math.round(window.innerHeight * 0.65));
        shellEl.style.top = Math.round(Math.min(maxTop, Math.max(minTop, state.customTopPx))) + 'px';
      }
      if (toggleBtn) {
        const isHalf = state.mode === 'half' || (state.mode === 'custom' && Number(state.customTopPx) > window.innerHeight * 0.3);
        toggleBtn.textContent = isHalf ? '⛶ Full Screen' : '⬓ Half Screen';
        toggleBtn.setAttribute('aria-label', isHalf ? 'Expand Modular Rack to full screen' : 'Dock Modular Rack to lower half of screen');
      }
      if (HX.modularRack && typeof HX.modularRack.resize === 'function') {
        try { HX.modularRack.resize(); } catch (_) {}
      }
      if (!fromResize) {
        window.dispatchEvent(new Event('resize'));
      }
    } finally {
      inApplyGeometry = false;
    }
  }

  function ensureShell() {
    shellEl = document.getElementById('viewModular');
    if (!shellEl) {
      shellEl = h('section.view-modular.hx-modular-plugin-shell#viewModular', {
        'aria-label': 'HypnoDAW Modular Rack Plug-in',
        hidden: true,
      });
      document.body.appendChild(shellEl);
    }
    if (shellEl.dataset.pluginShellInit === '1') return shellEl;
    shellEl.dataset.pluginShellInit = '1';
    shellEl.classList.add('hx-modular-plugin-shell');

    toggleBtn = h('button.hx-mod-shell-btn#btnModularHalfToggle', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        const isHalf = state.mode === 'half' || (state.mode === 'custom' && Number(state.customTopPx) > window.innerHeight * 0.3);
        setMode(isHalf ? 'full' : 'half');
      },
    }, '⬓ Half Screen');

    const closeBtn = h('button.hx-mod-shell-btn.close#btnModularPluginClose', {
      type: 'button',
      'aria-label': 'Close Modular Rack Plug-in',
      title: 'Close Modular Rack Plug-in (Esc)',
      onclick: (e) => {
        e.stopPropagation();
        close();
      },
    }, '×');

    const bar = h('div.hx-mod-shell-bar#hxModularPluginBar', {
      title: 'Drag down to dock to lower half of screen · Double-click to toggle Full / Half',
      ondblclick: (e) => {
        if (e.target && e.target.closest && e.target.closest('button')) return;
        setMode(state.mode === 'full' ? 'half' : 'full');
      },
    },
      h('div.hx-mod-shell-left', null,
        h('span.hx-mod-shell-badge', null, 'PLUG-IN'),
        h('span.hx-mod-shell-title', null, 'Modular Rack · 10-Module Eurorack Synth')),
      h('div.hx-mod-shell-grip', { 'aria-hidden': 'true' }),
      h('div.hx-mod-shell-actions', null, toggleBtn, closeBtn));

    bar.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      if (e.target && e.target.closest && e.target.closest('button')) return;
      e.preventDefault();
      const startY = e.clientY;
      const startTop = shellEl.getBoundingClientRect().top;
      const minTop = topbarHeight();
      const maxTop = Math.max(minTop + 120, Math.round(window.innerHeight * 0.65));
      shellEl.classList.add('dragging');

      const onMove = (ev) => {
        const nextTop = Math.min(maxTop, Math.max(minTop, startTop + (ev.clientY - startY)));
        state.mode = 'custom';
        state.customTopPx = nextTop;
        shellEl.style.top = Math.round(nextTop) + 'px';
        shellEl.classList.toggle('mode-half', nextTop >= window.innerHeight * 0.32);
      };

      const onUp = () => {
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onUp);
        shellEl.classList.remove('dragging');
        const curTop = shellEl.getBoundingClientRect().top;
        const halfTop = Math.round(window.innerHeight * 0.5);
        if (curTop <= minTop + 48) {
          setMode('full');
        } else if (Math.abs(curTop - halfTop) <= 64) {
          setMode('half');
        } else {
          state.mode = 'custom';
          state.customTopPx = curTop;
          applyGeometry();
        }
      };

      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      window.addEventListener('pointercancel', onUp);
    });

    bodyEl = h('div.hx-mod-shell-body#hxModularPluginBody');
    shellEl.replaceChildren(bar, bodyEl);
    return shellEl;
  }

  function setMode(nextMode) {
    state.mode = nextMode === 'half' ? 'half' : 'full';
    state.customTopPx = null;
    if (state.open) applyGeometry();
  }

  function open(opts) {
    ensureShell();
    if (opts && (opts.mode === 'half' || opts.mode === 'full')) {
      state.mode = opts.mode;
      state.customTopPx = null;
    } else if (!state.open) {
      state.mode = 'full';
      state.customTopPx = null;
    }
    state.open = true;
    shellEl.hidden = false;
    applyGeometry();
    if (bodyEl && HX.modularRack && typeof HX.modularRack.mount === 'function') {
      HX.modularRack.mount(bodyEl);
    }
    return state.open;
  }

  function close() {
    if (!state.open && (!shellEl || shellEl.hidden)) return;
    state.open = false;
    if (HX.modularRack && typeof HX.modularRack.unmount === 'function') {
      HX.modularRack.unmount();
    }
    if (shellEl) shellEl.hidden = true;
  }

  function toggle(opts) {
    return state.open ? close() : open(opts);
  }

  window.addEventListener('resize', () => {
    if (state.open) applyGeometry(true);
  });

  document.addEventListener('keydown', (e) => {
    if (!state.open) return;
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (e.key === 'Escape') {
      const ae = document.activeElement;
      const tag = ae && String(ae.tagName || '').toUpperCase();
      if (tag === 'TEXTAREA' || tag === 'SELECT' || (ae && ae.isContentEditable) || (tag === 'INPUT' && !['button', 'submit', 'reset', 'checkbox', 'radio', 'range'].includes(String(ae.type || 'text').toLowerCase()))) {
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  });

  HX.modularPlugin = {
    open,
    close,
    toggle,
    setMode,
    isOpen: () => state.open,
    getMode: () => state.mode,
  };
})();
