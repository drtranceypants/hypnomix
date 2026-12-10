/* HypnoMix Studio · Session Templates & Collect All and Save (Ableton Live 12 workflow).
   Provides HX.templates:
     - New from Template… modal with 5 built-in starter templates:
       Empty, Band, Vocal + Beat, Electronic, Podcast
     - Save as Default Template (persisted in localStorage under 'hx_default_template')
     - Collect All and Save wired to POST /api/daw/collect-all (live) or mock summary (Demo mode). */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};
  const DEFAULT_KEY = 'hx_default_template';

  const STARTERS = [
    {
      id: 'empty',
      name: 'Empty',
      description: 'Clean blank canvas at 120 BPM — add tracks as you go or drop in stems.',
      tempo: 120,
      timeSig: [4, 4],
      tracks: [],
    },
    {
      id: 'band',
      name: 'Band',
      description: 'Record or mix a full band: Drums, Bass, Guitar, Keys (MIDI), and Lead Vocal.',
      tempo: 112,
      timeSig: [4, 4],
      tracks: [
        { name: 'Drums', kind: 'audio', color: '#e06c75' },
        { name: 'Bass', kind: 'audio', color: '#d19a66' },
        { name: 'Guitar', kind: 'audio', color: '#e5c07b' },
        { name: 'Keys', kind: 'midi', color: '#98c379' },
        { name: 'Lead Vocal', kind: 'audio', color: '#61afef' },
      ],
    },
    {
      id: 'vocal-beat',
      name: 'Vocal + Beat',
      description: 'Sing or rap over a stereo beat: Beat track plus Lead Vocal, Doubles, and Ad-libs.',
      tempo: 94,
      timeSig: [4, 4],
      tracks: [
        { name: 'Beat', kind: 'audio', color: '#d19a66' },
        { name: 'Lead Vocal', kind: 'audio', color: '#61afef' },
        { name: 'Vocal Doubles', kind: 'audio', color: '#56b6c2' },
        { name: 'Ad-libs', kind: 'audio', color: '#c678dd' },
      ],
    },
    {
      id: 'electronic',
      name: 'Electronic',
      description: 'Club and synth production at 128 BPM: Kick, Perc, Sub Bass, Lead Synth, Pad, and FX.',
      tempo: 128,
      timeSig: [4, 4],
      tracks: [
        { name: 'Kick', kind: 'midi', color: '#e06c75' },
        { name: 'Perc', kind: 'midi', color: '#d19a66' },
        { name: 'Sub Bass', kind: 'midi', color: '#e5c07b' },
        { name: 'Lead Synth', kind: 'midi', color: '#98c379' },
        { name: 'Pad', kind: 'midi', color: '#61afef' },
        { name: 'FX', kind: 'audio', color: '#c678dd' },
      ],
    },
    {
      id: 'podcast',
      name: 'Podcast',
      description: 'Voice recording and spoken-word editing: Host, Guest, Intro / Music bed, and SFX.',
      tempo: 100,
      timeSig: [4, 4],
      tracks: [
        { name: 'Host', kind: 'audio', color: '#61afef' },
        { name: 'Guest', kind: 'audio', color: '#98c379' },
        { name: 'Intro / Music', kind: 'audio', color: '#e5c07b' },
        { name: 'SFX', kind: 'audio', color: '#c678dd' },
      ],
    },
  ];

  function loadDefault() {
    try {
      const raw = localStorage.getItem(DEFAULT_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      return (parsed && typeof parsed === 'object') ? parsed : null;
    } catch (e) {
      return null;
    }
  }

  function saveDefault(tpl) {
    if (!tpl || typeof tpl !== 'object') return false;
    try {
      localStorage.setItem(DEFAULT_KEY, JSON.stringify(tpl));
      return true;
    } catch (e) {
      return false;
    }
  }

  function snapshotCurrentAsDefault() {
    const S = HX.S || {};
    const sess = S.session || {};
    const rawTracks = Array.isArray(sess.tracks) ? sess.tracks : (Array.isArray(S.tracks) ? S.tracks : []);
    const tracks = rawTracks
      .filter((t) => t && !t.isMaster && t.kind !== 'master')
      .map((t) => ({
        name: t.name || 'Track',
        kind: t.kind || 'audio',
        color: t.color || '#61afef',
      }));
    const sig = Array.isArray(sess.sig) ? sess.sig : (Array.isArray(sess.timeSig) ? sess.timeSig : [4, 4]);
    const tpl = {
      id: 'default',
      name: (sess.name ? sess.name + ' (Default)' : 'Default Template'),
      description: 'Saved default template (' + tracks.length + ' tracks).',
      tempo: Number(sess.tempo) || 120,
      timeSig: sig.slice(0, 2),
      tracks,
      savedAt: new Date().toISOString(),
    };
    const ok = saveDefault(tpl);
    if (HX.toast) {
      HX.toast(ok ? 'Saved current session as Default Template' : 'Could not save Default Template', 3500);
    }
    return ok ? tpl : null;
  }

  function applyTemplateLocal(tpl) {
    const S = HX.S || {};
    if (!S.session) S.session = {};
    S.session.name = tpl.name + ' Session';
    if (tpl.tempo) S.session.tempo = tpl.tempo;
    if (Array.isArray(tpl.timeSig) && tpl.timeSig.length === 2) {
      S.session.timeSig = tpl.timeSig.slice(0, 2);
      S.session.sig = tpl.timeSig.slice(0, 2);
    }
    const built = (tpl.tracks || []).map((t, idx) => ({
      id: 'tpl-' + tpl.id + '-' + (idx + 1),
      name: t.name,
      kind: t.kind || 'audio',
      color: t.color || '#61afef',
      volume: 0,
      faderDb: 0,
      pan: 0,
      mute: false,
      solo: false,
      arm: false,
      regions: [],
      clips: [],
      sends: (S.session.returns || []).map((r) => ({ id: r.id, db: -60 })),
      devices: [],
      meter: { rms: -60, pk: -60, clip: false, pkT: 0 },
    }));
    if (Array.isArray(S.session.tracks)) {
      S.session.tracks = built;
      if (S.ui && built.length) S.ui.trackId = built[0].id;
    }
    if (Array.isArray(S.tracks)) {
      const master = S.tracks.find((t) => t && (t.isMaster || t.kind === 'master'));
      const copy = built.slice();
      if (master) copy.push(master);
      S.tracks = copy;
    }
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.emit) {
      HX.emit('session');
      HX.emit('tracks');
    }
  }

  async function applyTemplate(tpl) {
    if (!tpl) return false;
    if (HX.mcp && HX.mcp.connected && HX.api && HX.api.inApp) {
      try {
        const res = await HX.api.post('/api/daw/new', {
          folder: (HX.S && HX.S.session && HX.S.session.folder) || '',
          name: tpl.name + ' Session',
          template: tpl.id,
        });
        if (HX.toast) HX.toast('Created session from template: ' + tpl.name, 3500);
        return res;
      } catch (e) {
        if (HX.toast) HX.toast('Could not create from template: ' + e.message, 5000);
        return false;
      }
    }
    applyTemplateLocal(tpl);
    if (HX.toast) HX.toast('Loaded template “' + tpl.name + '” (demo)', 3000);
    return true;
  }

  function formatCollectSummary(res, isDemo) {
    const copied = Array.isArray(res && res.copied) ? res.copied.length : 0;
    const local = Array.isArray(res && res.already_local) ? res.already_local.length : 0;
    const missing = Array.isArray(res && res.missing) ? res.missing.length : 0;
    const prefix = isDemo ? 'Collect All and Save (demo): ' : 'Collect All and Save: ';
    return prefix + copied + ' copied, ' + local + ' already local, ' + missing + ' missing';
  }

  async function collectAll() {
    const live = !!(HX.mcp && HX.mcp.connected && HX.api && HX.api.inApp);
    if (live) {
      try {
        const res = await HX.api.post('/api/daw/collect-all', {});
        if (HX.toast) HX.toast(formatCollectSummary(res, false), 5000);
        return res;
      } catch (e) {
        if (HX.toast) HX.toast('Collect All and Save failed: ' + e.message, 6000);
        return { ok: false, error: e.message, copied: [], already_local: [], missing: [] };
      }
    }
    const tracks = (HX.S && HX.S.session && Array.isArray(HX.S.session.tracks))
      ? HX.S.session.tracks
      : ((HX.S && Array.isArray(HX.S.tracks)) ? HX.S.tracks : []);
    const localFiles = tracks
      .filter((t) => t && !t.isMaster && t.kind !== 'master')
      .map((t) => 'interchange/demo/audiofiles/' + (t.name || 'track').toLowerCase().replace(/\s+/g, '_') + '.wav');
    const mockRes = {
      ok: true,
      demo: true,
      copied: [],
      already_local: localFiles,
      missing: [],
    };
    if (HX.toast) HX.toast(formatCollectSummary(mockRes, true), 4500);
    return mockRes;
  }

  let modalEl = null;
  let prevFocusEl = null;

  function closeModal() {
    if (modalEl && modalEl.parentNode) {
      modalEl.parentNode.removeChild(modalEl);
    }
    modalEl = null;
    const back = prevFocusEl;
    prevFocusEl = null;
    try { if (back && typeof back.focus === 'function') back.focus(); } catch (e) {}
  }

  function openModal() {
    if (!modalEl && typeof document !== 'undefined') prevFocusEl = document.activeElement || null;
    if (modalEl && modalEl.parentNode) modalEl.parentNode.removeChild(modalEl);
    modalEl = null;
    const wrap = document.createElement('div');
    wrap.className = 'overlay';
    wrap.id = 'templatesModal';
    wrap.setAttribute('role', 'dialog');
    wrap.setAttribute('aria-modal', 'true');
    wrap.setAttribute('aria-label', 'New from Template');

    wrap.style.padding = '12px';
    wrap.style.boxSizing = 'border-box';
    wrap.style.overflowY = 'auto';

    const box = document.createElement('div');
    box.className = 'noeng-box';
    box.style.width = '100%';
    box.style.maxWidth = 'min(560px, calc(100vw - 24px))';
    box.style.boxSizing = 'border-box';

    const title = document.createElement('h2');
    title.textContent = 'New from Template…';
    box.appendChild(title);

    const sub = document.createElement('p');
    sub.textContent = 'Pick a starter layout to jump straight into making music, save your current track setup as your Default Template, or collect external audio and SoundFonts into this session folder.';
    box.appendChild(sub);

    const list = document.createElement('div');
    list.style.display = 'grid';
    list.style.gap = '8px';
    list.style.margin = '12px 0';

    const savedDef = loadDefault();
    const items = savedDef ? [savedDef].concat(STARTERS) : STARTERS.slice();

    items.forEach((tpl) => {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'btn';
      row.style.display = 'flex';
      row.style.flexWrap = 'wrap';
      row.style.justifyContent = 'space-between';
      row.style.alignItems = 'center';
      row.style.gap = '4px 8px';
      row.style.width = '100%';
      row.style.height = 'auto';
      row.style.minHeight = '36px';
      row.style.whiteSpace = 'normal';
      row.style.textAlign = 'left';
      row.style.padding = '8px 12px';
      row.style.boxSizing = 'border-box';
      row.dataset.templateId = tpl.id;

      const left = document.createElement('span');
      left.style.minWidth = '0';
      left.style.flex = '1 1 180px';
      left.style.overflowWrap = 'anywhere';
      const strong = document.createElement('strong');
      strong.textContent = tpl.name;
      const desc = document.createElement('span');
      desc.style.opacity = '0.75';
      desc.style.marginLeft = '8px';
      desc.textContent = tpl.description || '';
      left.appendChild(strong);
      left.appendChild(desc);

      const meta = document.createElement('span');
      meta.style.opacity = '0.7';
      meta.style.fontSize = '12px';
      meta.style.flexShrink = '0';
      meta.style.whiteSpace = 'nowrap';
      meta.textContent = (tpl.tempo || 120) + ' BPM · ' + (tpl.tracks ? tpl.tracks.length : 0) + ' trk';

      row.appendChild(left);
      row.appendChild(meta);
      row.addEventListener('click', () => {
        applyTemplate(tpl);
        closeModal();
      });
      list.appendChild(row);
    });
    box.appendChild(list);

    const actions = document.createElement('div');
    actions.className = 'row';
    actions.style.display = 'flex';
    actions.style.flexWrap = 'wrap';
    actions.style.gap = '8px';
    actions.style.justifyContent = 'flex-end';
    actions.style.marginTop = '12px';

    const btnSaveDef = document.createElement('button');
    btnSaveDef.type = 'button';
    btnSaveDef.className = 'btn';
    btnSaveDef.id = 'btnSaveDefaultTemplate';
    btnSaveDef.textContent = 'Save as Default Template';
    btnSaveDef.addEventListener('click', () => {
      snapshotCurrentAsDefault();
      openModal();
    });

    const btnCollect = document.createElement('button');
    btnCollect.type = 'button';
    btnCollect.className = 'btn';
    btnCollect.id = 'btnModalCollectAll';
    btnCollect.textContent = 'Collect All and Save';
    btnCollect.addEventListener('click', () => {
      collectAll();
    });

    const btnClose = document.createElement('button');
    btnClose.type = 'button';
    btnClose.className = 'btn';
    btnClose.textContent = 'Close';
    btnClose.addEventListener('click', closeModal);

    actions.appendChild(btnSaveDef);
    actions.appendChild(btnCollect);
    actions.appendChild(btnClose);
    box.appendChild(actions);

    wrap.appendChild(box);
    wrap.addEventListener('click', (ev) => {
      if (ev.target === wrap) closeModal();
    });
    document.body.appendChild(wrap);
    modalEl = wrap;
    try {
      const firstRow = list.children && list.children[0];
      if (firstRow && typeof firstRow.focus === 'function') firstRow.focus();
    } catch (e) {}
  }

  function wireButtons() {
    const btnTpl = document.getElementById('btnTemplates');
    if (btnTpl && !btnTpl.dataset.hxWired) {
      btnTpl.dataset.hxWired = '1';
      btnTpl.addEventListener('click', openModal);
    }
    const btnCol = document.getElementById('btnCollectAll');
    if (btnCol && !btnCol.dataset.hxWired) {
      btnCol.dataset.hxWired = '1';
      btnCol.addEventListener('click', collectAll);
    }
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && modalEl) closeModal();
    });
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', wireButtons);
    } else {
      wireButtons();
    }
  }

  HX.templates = {
    DEFAULT_KEY,
    STARTERS,
    loadDefault,
    saveDefault,
    snapshotCurrentAsDefault,
    applyTemplate,
    collectAll,
    openModal,
    closeModal,
    formatCollectSummary,
  };
})();
