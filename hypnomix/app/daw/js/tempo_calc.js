/* HypnoDAW — Delay, Reverb & Pitch-BPM Sync Calculator (v1.8.0)
   Shortcut: ⌥⇧D · Menu: Options ▾ → Delay & Reverb BPM Calculator…
   Live-synced to the DAW session BPM with 1-click copy on every ms/Hz value. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  const DIVISIONS = [
    { label: '1/1 Bar',  beats: 4 },
    { label: '1/2 Note', beats: 2 },
    { label: '1/4 Note', beats: 1 },
    { label: '1/8 Note', beats: 0.5 },
    { label: '1/16 Note', beats: 0.25 },
    { label: '1/32 Note', beats: 0.125 },
  ];

  const state = {
    open: false,
    bpm: 120,
    sampleBpm: 128,
    syncToSession: true,
  };

  let drawer = null;
  let bpmInput = null;
  let sampleInput = null;
  let tbody = null;
  let revGrid = null;
  let stretchOut = null;

  function sessionBpm() {
    const S = HX.S || {};
    const b = Number((S.session && ((HX.grid && HX.grid.playedTempo && HX.grid.playedTempo()) || S.session.tempo || S.session.bpm)) || S.tempo || S.bpm);   /* NaN, 0 or out of range: 120 below */
    return (Number.isFinite(b) && b >= 20 && b <= 320) ? b : 120;
  }

  function calcDelayTable(bpm) {
    const safeBpm = Math.max(20, Math.min(320, Number(bpm) || 120));
    const beatMs = 60000 / safeBpm;
    return DIVISIONS.map((d) => {
      const straightMs = beatMs * d.beats;
      const dottedMs = straightMs * 1.5;
      const tripletMs = straightMs * (2 / 3);
      return {
        label: d.label,
        straightMs,
        straightHz: 1000 / straightMs,
        dottedMs,
        dottedHz: 1000 / dottedMs,
        tripletMs,
        tripletHz: 1000 / tripletMs,
      };
    });
  }

  function calcReverbPresets(bpm) {
    const safeBpm = Math.max(20, Math.min(320, Number(bpm) || 120));
    const beatMs = 60000 / safeBpm;
    return [
      { name: 'Tight Room (1/2 Bar)',  preDelayMs: beatMs / 16, decayMs: beatMs * 2 - beatMs / 16 },
      { name: 'Vocal Plate (1 Bar)',   preDelayMs: beatMs / 8,  decayMs: beatMs * 4 - beatMs / 8 },
      { name: 'Arena Hall (2 Bars)',   preDelayMs: beatMs / 4,  decayMs: beatMs * 8 - beatMs / 4 },
      { name: 'Ambient Tail (4 Bars)', preDelayMs: beatMs / 4,  decayMs: beatMs * 16 - beatMs / 4 },
    ];
  }

  function calcPitchShift(fromBpm, toBpm) {
    const a = Math.max(20, Math.min(320, Number(fromBpm) || 120));
    const b = Math.max(20, Math.min(320, Number(toBpm) || 120));
    const semitones = 12 * Math.log2(b / a);
    const pct = ((b / a) - 1) * 100;
    return { semitones, pct };
  }

  function copyVal(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(() => {
        if (HX.toast) HX.toast('Copied ' + text, 1600);
      }).catch(() => {
        if (HX.toast) HX.toast('Clipboard unavailable — value: ' + text, 2000);
      });
    } else if (HX.toast) {
      HX.toast('Value: ' + text, 1800);
    }
  }

  function renderValues() {
    if (!tbody || !revGrid || !stretchOut) return;
    const rows = calcDelayTable(state.bpm);
    tbody.replaceChildren();
    rows.forEach((r) => {
      const mkCell = (ms, hz) => {
        const msTxt = ms >= 100 ? ms.toFixed(1) + ' ms' : ms.toFixed(2) + ' ms';
        const hzTxt = hz.toFixed(2) + ' Hz';
        return h('td', null,
          h('button.hx-tc-cell-btn', {
            type: 'button',
            title: 'Click to copy ' + msTxt,
            onclick: () => copyVal(msTxt),
          }, msTxt, h('span.hx-tc-hz', null, hzTxt)),
        );
      };
      tbody.appendChild(h('tr', null,
        h('td', null, h('strong', null, r.label)),
        mkCell(r.straightMs, r.straightHz),
        mkCell(r.dottedMs, r.dottedHz),
        mkCell(r.tripletMs, r.tripletHz),
      ));
    });

    revGrid.replaceChildren();
    calcReverbPresets(state.bpm).forEach((rv) => {
      const pre = rv.preDelayMs.toFixed(1) + ' ms';
      const dec = (rv.decayMs / 1000).toFixed(2) + ' s';
      revGrid.appendChild(h('div.hx-tc-rev-card', null,
        h('span.hx-tc-rev-name', null, rv.name),
        h('span.hx-tc-rev-meta', null, 'Pre-delay ' + pre + ' · Decay ' + dec),
      ));
    });

    const sh = calcPitchShift(state.sampleBpm, state.bpm);
    const sign = sh.semitones >= 0 ? '+' : '';
    const pctSign = sh.pct >= 0 ? '+' : '';
    stretchOut.textContent = sign + sh.semitones.toFixed(2) + ' st (' + pctSign + sh.pct.toFixed(1) + '%)';
  }

  function buildDrawer() {
    if (drawer) return drawer;
    bpmInput = h('input.hx-tc-bpm-input#hxTcBpm', {
      type: 'number', min: 20, max: 320, step: 0.5, value: String(state.bpm),
      'aria-label': 'Calculator BPM',
      oninput: (e) => {
        /* a half-typed value ("", "1", "-") is not a tempo yet: the table keeps the last one instead of jumping to 120 or 20 */
        const n = Number(e.target.value);
        if (e.target.value === '' || !Number.isFinite(n) || n < 20 || n > 320) return;
        state.syncToSession = false;
        state.bpm = n;
        renderValues();
      },
      onchange: (e) => { e.target.value = String(state.bpm); },
    });
    const syncBtn = h('button.hx-tc-btn#hxTcSyncBtn', {
      type: 'button',
      onclick: () => {
        state.syncToSession = true;
        state.bpm = sessionBpm();
        bpmInput.value = String(state.bpm);
        renderValues();
      },
    }, 'Sync Session BPM');

    tbody = h('tbody#hxTcTbody');
    revGrid = h('div.hx-tc-rev-grid#hxTcRevGrid');
    sampleInput = h('input.hx-tc-bpm-input#hxTcSampleBpm', {
      type: 'number', min: 20, max: 320, step: 0.5, value: String(state.sampleBpm),
      'aria-label': 'Sample Original BPM',
      oninput: (e) => {
        const n = Number(e.target.value);
        if (e.target.value === '' || !Number.isFinite(n) || n < 20 || n > 320) return;
        state.sampleBpm = n;
        renderValues();
      },
      onchange: (e) => { e.target.value = String(state.sampleBpm); },
    });
    stretchOut = h('span.hx-tc-stretch-out#hxTcStretchOut', null, '+0.00 st');

    drawer = h('aside.hx-tc-drawer#hxTempoCalcDrawer', { role: 'region', 'aria-label': 'Delay and Reverb BPM Calculator', hidden: true },
      h('div.hx-tc-head', null,
        h('div.hx-tc-title', null, 'Delay & Reverb BPM Calculator', h('span.hx-tc-badge', null, '⌥⇧D')),
        h('button.hx-tc-close#hxTcClose', { type: 'button', 'aria-label': 'Close Calculator', onclick: close }, '×'),
      ),
      h('div.hx-tc-body', null,
        h('div.hx-tc-bpm-bar', null,
          h('div', null, 'Tempo (BPM): ', bpmInput),
          syncBtn,
        ),
        h('div.hx-tc-sec-h', null, 'Delay Times & LFO Rates (click any cell to copy)'),
        h('table.hx-tc-table', null,
          h('thead', null, h('tr', null,
            h('th', null, 'Note'),
            h('th', null, 'Straight'),
            h('th', null, 'Dotted'),
            h('th', null, 'Triplet'),
          )),
          tbody,
        ),
        h('div.hx-tc-sec-h', null, 'Tempo-Locked Reverb Pre-Delay & Decay'),
        revGrid,
        h('div.hx-tc-sec-h', null, 'Sample Pitch ↔ BPM Stretch'),
        h('div.hx-tc-stretch-row', null,
          h('span', null, 'Sample BPM:'),
          sampleInput,
          h('span', null, '→ Song BPM:'),
          stretchOut,
        ),
      ),
    );
    document.body.appendChild(drawer);
    renderValues();
    return drawer;
  }

  function open() {
    if (state.syncToSession) state.bpm = sessionBpm();
    buildDrawer();
    bpmInput.value = String(state.bpm);
    renderValues();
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
    HX.on('session', () => {
      if (state.open && state.syncToSession) {
        const b = sessionBpm();
        if (b !== state.bpm) {
          state.bpm = b;
          if (bpmInput) bpmInput.value = String(b);
          renderValues();
        }
      }
    });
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
    if (!e.metaKey && !e.ctrlKey && e.altKey && e.shiftKey && e.code === 'KeyD' && !isTextEditable) {
      e.preventDefault();
      toggle();
    }
  });

  function wireMenu() {
    const btn = document.getElementById('btnOptTempoCalc');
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

  HX.tempoCalc = { open, close, toggle, calcDelayTable, calcReverbPresets, calcPitchShift, isOpen: () => state.open };
})();
