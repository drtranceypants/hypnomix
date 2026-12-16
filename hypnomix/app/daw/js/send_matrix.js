/* HypnoDAW · Visual Send & Sidechain Routing Matrix (v1.8.0)
 * Compact console grid of Track -> Return sends (undoable dB + Pre/Post fader)
 * plus 1-click Sidechain Ducking presets (Kick -> Bass, Vocal -> Keys, Vocal -> Reverb).
 * Shortcut: Option+Shift+Y
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;

  const state = {
    open: false,
    dragging: false,
  };

  let drawerEl = null;

  function fmtDb(db) {
    const n = Number(db);
    if (!Number.isFinite(n) || n <= -59.5) return '-∞';
    return (n > 0 ? '+' : '') + n.toFixed(1);
  }

  function findTrackByPattern(tracks, re) {
    return tracks.find((t) => t && re.test(String(t.name || '')));
  }

  function findCompressorPluginIndex(tr) {
    const devs = (tr && Array.isArray(tr.devices)) ? tr.devices : [];
    for (let i = 0; i < devs.length; i++) {
      const d = devs[i];
      if (!d) continue;
      if (d.kind === 'comp' || /\b(comp|compressor|sidechain|duck|gate)\b/i.test(String(d.name || '') + ' ' + String(d.uid || ''))) {
        return typeof d.index === 'number' ? d.index : i;
      }
    }
    return -1;
  }

  function wireSidechainPreset(label, srcRe, dstRe) {
    const sess = HX.S && HX.S.session;
    if (!sess) return;
    const all = [...(sess.tracks || []), ...(sess.returns || [])].filter(Boolean);
    const src = findTrackByPattern(all, srcRe);
    const dst = findTrackByPattern(all, dstRe);
    if (!src || !dst || src.id === dst.id) {
      if (HX.toast) HX.toast(label + ': matching source/target tracks not found in this session', 2600);
      return;
    }
    const pi = findCompressorPluginIndex(dst);
    if (pi < 0) {
      if (HX.toast) HX.toast(label + ': add a Compressor on "' + dst.name + '" first to key sidechain', 2800);
      return;
    }
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (HX.refuseEdit) HX.refuseEdit([]);
      return;
    }
    if (typeof HX.edit === 'function') {
      const ok = HX.edit({ trackId: dst.id, param: 'sidechain', key: pi }, { source: src.id, tap: 'pre_fader' });
      if (ok !== false && HX.toast) HX.toast('Sidechain routed: ' + src.name + ' → ' + dst.name + ' (undoable)', 2400);
    }
  }

  async function resetAllSends() {
    const sess = HX.S && HX.S.session;
    if (!sess || !Array.isArray(sess.tracks)) return;
    const ops = [];
    sess.tracks.forEach((tr) => {
      (tr.sends || []).forEach((s) => {
        if (Number(s.db) > -59.5) {
          ops.push({ trackId: tr.id, param: 'send', key: s.index, before: Number(s.db), after: -60 });
        }
      });
    });
    if (!ops.length) {
      if (HX.toast) HX.toast('All sends are already at -∞ dB', 1800);
      return;
    }
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (HX.refuseEdit) HX.refuseEdit([]);
      return;
    }
    if (typeof HX.commit === 'function') {
      const res = await HX.commit('Reset all sends', ops, 'you');
      if (res === false) return;
    } else if (typeof HX.edit === 'function') {
      ops.forEach((op) => HX.edit({ trackId: op.trackId, param: 'send', key: op.key }, op.after));
    }
    if (HX.toast) HX.toast('Reset ' + ops.length + ' send' + (ops.length === 1 ? '' : 's') + ' to -∞ dB (⌘Z to undo)', 2200);
    render();
  }

  async function setAllPostFader() {
    const sess = HX.S && HX.S.session;
    if (!sess || !Array.isArray(sess.tracks)) return;
    const ops = [];
    sess.tracks.forEach((tr) => {
      (tr.sends || []).forEach((s) => {
        if (s.postFader === false) {
          ops.push({ trackId: tr.id, param: 'sendPos', key: s.index, before: false, after: true });
        }
      });
    });
    if (!ops.length) {
      if (HX.toast) HX.toast('All sends are already Post-Fader', 1800);
      return;
    }
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (HX.refuseEdit) HX.refuseEdit([]);
      return;
    }
    if (typeof HX.commit === 'function') {
      const res = await HX.commit('Set all sends Post-Fader', ops, 'you');
      if (res === false) return;
    } else if (typeof HX.edit === 'function') {
      ops.forEach((op) => HX.edit({ trackId: op.trackId, param: 'sendPos', key: op.key }, true));
    }
    if (HX.toast) HX.toast('Switched ' + ops.length + ' send' + (ops.length === 1 ? '' : 's') + ' to Post-Fader', 2200);
    render();
  }

  function ensureDrawer() {
    if (drawerEl && drawerEl.isConnected) return drawerEl;
    drawerEl = h('aside.hx-sm-drawer#hxSendMatrix', {
      role: 'dialog',
      'aria-label': 'Send and Sidechain Routing Matrix',
      hidden: true,
    });
    document.body.appendChild(drawerEl);
    return drawerEl;
  }

  function render() {
    const el = ensureDrawer();
    el.hidden = !state.open;
    if (!state.open) return;

    const sess = (HX.S && HX.S.session) || {};
    const tracks = Array.isArray(sess.tracks) ? sess.tracks : [];
    const returns = Array.isArray(sess.returns) ? sess.returns : [];

    // Collect distinct send columns across tracks (or fall back to session returns)
    const sendCols = [];
    const seenIdx = new Set();
    tracks.forEach((tr) => {
      (tr.sends || []).forEach((s) => {
        if (!seenIdx.has(s.index)) {
          seenIdx.add(s.index);
          sendCols.push({ index: s.index, name: s.name || ('Return ' + (s.index + 1)) });
        }
      });
    });
    sendCols.sort((a, b) => a.index - b.index);

    const head = h('div.hx-sm-head', null,
      h('div.hx-sm-title', null,
        h('span.hx-sm-ico', null, '⇄'),
        h('strong', null, 'Send & Sidechain Matrix'),
        h('span.hx-sm-kbd', null, '⌥⇧Y')),
      h('button.btn.sm', {
        type: 'button',
        'aria-label': 'Close Send Matrix',
        onclick: close,
      }, '×'));

    const quick = h('div.hx-sm-quick', null,
      h('span.hx-sm-qlbl', null, '1-Click Sidechain:'),
      h('button.hx-sm-btn', { type: 'button', onclick: () => wireSidechainPreset('Kick → Bass', /\b(kick|drum|drums)\b/i, /\b(bass|808|sub\s*bass)\b/i) }, 'Kick → Bass'),
      h('button.hx-sm-btn', { type: 'button', onclick: () => wireSidechainPreset('Vocal → Keys', /\b(vocal|vox)\b/i, /\b(keys?|piano|synth|pad)\b/i) }, 'Vocal → Keys'),
      h('button.hx-sm-btn', { type: 'button', onclick: () => wireSidechainPreset('Vocal → Reverb', /\b(vocal|vox)\b/i, /\b(reverb|verb|hall)\b/i) }, 'Vocal → Reverb'),
      h('button.hx-sm-btn', { type: 'button', onclick: setAllPostFader }, 'All Post-Fader'),
      h('button.hx-sm-btn.warn', { type: 'button', onclick: resetAllSends }, 'Reset Sends'));

    let tableWrap;
    if (!tracks.length || !sendCols.length) {
      tableWrap = h('div.hx-sm-table-wrap', null,
        h('div.hx-sm-empty', null,
          returns.length
            ? 'No active track sends configured yet. Add a send from the Mixer to control it here.'
            : 'No return tracks in this session yet. Add a Return track in Mixer to route sends.'));
    } else {
      const thead = h('thead', null,
        h('tr', null,
          h('th', null, 'Track'),
          ...sendCols.map((col) => h('th', null, col.name))));

      const tbody = h('tbody', null, ...tracks.map((tr) => {
        const tds = sendCols.map((col) => {
          const s = (tr.sends || []).find((x) => x.index === col.index);
          if (!s) return h('td', null, h('span.hx-sm-db', null, '—'));
          const curDb = Number.isFinite(Number(s.db)) ? Number(s.db) : -60;
          const isPost = s.postFader !== false;
          const dbLbl = h('span.hx-sm-db' + (curDb > -30 ? '.hot' : ''), null, fmtDb(curDb));
          let startDb = curDb;
          /* one-shot: drop BOTH window listeners whichever fires (a { once } pair leaves the other behind on every drag) */
          const finishDrag = () => {
            state.dragging = false;
            window.removeEventListener('pointerup', finishDrag);
            window.removeEventListener('pointercancel', finishDrag);
          };
          const rng = h('input.hx-sm-rng', {
            type: 'range',
            min: '-60',
            max: '6',
            step: '0.5',
            value: String(Math.max(-60, Math.min(6, curDb))),
            'aria-label': tr.name + ' send to ' + col.name,
            onfocus: () => { startDb = Number.isFinite(Number(s.db)) ? Number(s.db) : -60; },
            onpointerdown: () => {
              state.dragging = true;
              startDb = Number.isFinite(Number(s.db)) ? Number(s.db) : -60;
              window.addEventListener('pointerup', finishDrag);
              window.addEventListener('pointercancel', finishDrag);
            },
            oninput: (e) => {
              const v = Number(e.target.value);
              dbLbl.textContent = fmtDb(v);
              dbLbl.classList.toggle('hot', v > -30);
              if (typeof HX.live === 'function') {
                HX.live({ trackId: tr.id, param: 'send', key: s.index }, v);
              } else {
                s.db = v;
              }
            },
            onchange: (e) => {
              state.dragging = false;
              const v = Number(e.target.value);
              if (Math.abs(v - startDb) < 0.01) return;
              if (typeof HX.commit === 'function') {
                HX.commit('Send level', [{ trackId: tr.id, param: 'send', key: s.index, before: startDb, after: v }], 'you');
              } else if (typeof HX.edit === 'function') {
                HX.edit({ trackId: tr.id, param: 'send', key: s.index }, v);
              }
              startDb = v;
            },
          });
          const posBtn = h('button.hx-sm-pos' + (isPost ? '' : '.pre'), {
            type: 'button',
            title: isPost ? 'Post-Fader (click for Pre-Fader)' : 'Pre-Fader (click for Post-Fader)',
            onclick: () => {
              const nextPost = !isPost;
              if (typeof HX.edit === 'function') {
                HX.edit({ trackId: tr.id, param: 'sendPos', key: s.index }, nextPost);
              }
              render();
            },
          }, isPost ? 'Post' : 'Pre');
          return h('td', null, h('div.hx-sm-cell', null, rng, dbLbl, posBtn));
        });

        return h('tr', null,
          h('td', null,
            h('div.hx-sm-tr-name', null,
              h('span.hx-sm-dot', { style: { background: tr.color || '#61afef' } }),
              h('span.hx-sm-tlabel', { title: tr.name }, tr.name))),
          ...tds);
      }));

      tableWrap = h('div.hx-sm-table-wrap', null, h('table.hx-sm-table', null, thead, tbody));
    }

    const foot = h('div.hx-sm-foot', null,
      h('span', null, tracks.length + ' tracks · ' + sendCols.length + ' return bus' + (sendCols.length === 1 ? '' : 'es')),
      h('span', null, 'All send & sidechain changes are undoable (⌘Z)'));

    el.replaceChildren(head, quick, tableWrap, foot);
  }

  function open() {
    state.open = true;
    render();
    return true;
  }

  function close() {
    if (!state.open) return;
    state.open = false;
    if (drawerEl) drawerEl.hidden = true;
  }

  function toggle() {
    return state.open ? close() : open();
  }

  function isTextTyping(el) {
    if (!el) return false;
    const tag = String(el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
    if (tag === 'INPUT') {
      const t = String(el.type || 'text').toLowerCase();
      return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range'].includes(t);
    }
    return !!el.isContentEditable;
  }

  function sliderFocusedInDrawer() {
    const ae = typeof document !== 'undefined' && document.activeElement;
    return !!(drawerEl && ae && drawerEl.contains(ae) && String(ae.tagName || '').toUpperCase() === 'INPUT');
  }

  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    const typing = isTextTyping(e.target);
    if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyY' && !typing) {
      e.preventDefault();
      toggle();
      return;
    }
    if (e.key === 'Escape' && state.open && !typing) {
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  });

  if (typeof HX.on === 'function') {
    const safeRefresh = () => { if (state.open && !state.dragging && !sliderFocusedInDrawer()) render(); };
    HX.on('session', safeRefresh);
    HX.on('session-light', safeRefresh);
    HX.on('edit', safeRefresh);
    HX.on('param', safeRefresh);
    HX.on('history', () => { if (state.open && !state.dragging) render(); });
  }

  function wireMenu() {
    const btn = typeof document !== 'undefined' && document.getElementById('btnOptSendMatrix');
    if (btn && !btn.dataset.smWired) {
      btn.dataset.smWired = '1';
      btn.addEventListener('click', () => {
        if (HX.closeTopMenus) HX.closeTopMenus();
        toggle();
      });
    }
  }
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenu);
    else wireMenu();
  }

  HX.sendMatrix = { open, close, toggle, isOpen: () => state.open };
})();
