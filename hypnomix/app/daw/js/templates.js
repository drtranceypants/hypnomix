/* HypnoDAW · Session Templates & Collect All and Save (Ableton Live 12 workflow).
   Provides HX.templates:
     - New from Template… modal with 5 built-in starter templates:
       Empty, Band, Vocal + Beat, Electronic, Podcast
     - Save as Default Template (persisted in localStorage under 'hx_default_template')
     - Collect All and Save wired to POST /api/daw/collect-all (live) or mock summary (Demo mode). */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};
  const DEFAULT_KEY = 'hx_default_template';
  const ENGINE_DEFAULT_NAME = 'HypnoMix Default';
  let engineTemplatesCache = [];

  function hasEngineTool(name) {
    if (!HX.mcp || !HX.mcp.connected || typeof HX.mcp.call !== 'function') return false;
    const alt = name.includes('/') ? name.replace(/\//g, '_') : name.replace(/_/, '/');
    if (Array.isArray(HX.mcp.tools)) return HX.mcp.tools.includes(name) || HX.mcp.tools.includes(alt);
    return typeof HX.mcp.has === 'function' && !!(HX.mcp.has(name) || HX.mcp.has(alt));
  }
  function engineToolName(name) {
    const alt = name.includes('/') ? name.replace(/\//g, '_') : name.replace(/_/, '/');
    if (HX.mcp && Array.isArray(HX.mcp.tools) && !HX.mcp.tools.includes(name) && HX.mcp.tools.includes(alt)) return alt;
    return name;
  }

  async function listEngineTemplates() {
    if (!hasEngineTool('session_list_templates')) {
      engineTemplatesCache = [];
      return [];
    }
    try {
      const res = await HX.mcp.call(engineToolName('session_list_templates'), {}, { quiet: true });
      const raw = Array.isArray(res) ? res : ((res && (res.templates || res.items)) || []);
      engineTemplatesCache = raw.map((item) => {
        const name = typeof item === 'string' ? item : String((item && (item.name || item.id)) || '');
        if (!name) return null;
        return {
          id: 'engine:' + name,
          engineName: name,
          engineTemplate: true,
          name,
          description: (item && item.description) || 'Saved engine session template (full tracks, plugins, sends & routing)',
          path: (item && item.path) || '',
          tempo: (item && item.tempo) || null,
          tracks: (item && Array.isArray(item.tracks)) ? item.tracks : null,
        };
      }).filter(Boolean);
      return engineTemplatesCache.slice();
    } catch (_) {
      return engineTemplatesCache.slice();
    }
  }

  async function saveEngineTemplate(name, description, overwrite) {
    const cleanName = String(name || '').trim() || ENGINE_DEFAULT_NAME;
    const desc = String(description || 'HypnoDAW session template').trim();
    if (!hasEngineTool('session_save_template')) {
      return { ok: false, localOnly: true, name: cleanName };
    }
    const res = await HX.mcp.call(engineToolName('session_save_template'), {
      name: cleanName,
      description: desc,
      overwrite: overwrite !== false,
    });
    await listEngineTemplates().catch(() => {});
    return Object.assign({ ok: true, engineTemplate: true, name: cleanName }, res || {});
  }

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
    {
      id: 'indie-folk',
      name: 'Indie Folk & Vocal Stack',
      description: 'Layered vocal harmonies & organic textures at 84 BPM: Lead, 2 Harmonies, Acoustic, Tape Keys, Bass, Room Perc & Ambience.',
      tempo: 84,
      timeSig: [4, 4],
      tracks: [
        { name: 'Lead Vocal', kind: 'audio', color: '#61afef' },
        { name: 'Harmony High', kind: 'audio', color: '#56b6c2' },
        { name: 'Harmony Low', kind: 'audio', color: '#c678dd' },
        { name: 'Acoustic Guitar', kind: 'audio', color: '#e5c07b' },
        { name: 'Tape Keys', kind: 'midi', color: '#98c379' },
        { name: 'Warm Bass', kind: 'audio', color: '#d19a66' },
        { name: 'Room Percussion', kind: 'audio', color: '#e06c75' },
        { name: 'Texture / Ambience', kind: 'audio', color: '#7c3aed' },
      ],
    },
    {
      id: 'remix-stems',
      name: 'Stem Remix & DJ',
      description: '4-stem remix layout at 122 BPM: Drums, Bass, Vocals, Music stems plus Chopped Vocal FX & Risers.',
      tempo: 122,
      timeSig: [4, 4],
      tracks: [
        { name: 'Drums Stem', kind: 'audio', color: '#e06c75' },
        { name: 'Bass Stem', kind: 'audio', color: '#d19a66' },
        { name: 'Vocals Stem', kind: 'audio', color: '#61afef' },
        { name: 'Music Stem', kind: 'audio', color: '#98c379' },
        { name: 'Vocal Chops FX', kind: 'audio', color: '#c678dd' },
        { name: 'Risers & Impacts', kind: 'audio', color: '#e5c07b' },
      ],
    },
    {
      id: 'mastering',
      name: 'Stereo Mastering',
      description: 'Dedicated mastering workspace with Mix Print plus Reference A & B tracks for loudness-matched comparison.',
      tempo: 120,
      timeSig: [4, 4],
      tracks: [
        { name: 'Mix Print', kind: 'audio', color: '#61afef' },
        { name: 'Reference A', kind: 'audio', color: '#98c379' },
        { name: 'Reference B', kind: 'audio', color: '#e5c07b' },
      ],
    },
  ];

  /* a tempo and a time signature a session can take: 20-999 BPM, a whole number of beats over 1/2/4/8/16 */
  const goodTempo = (v) => { const n = Number(v); return Number.isFinite(n) && n >= 20 && n <= 999 ? n : null; };
  const goodSig = (sig) => (Array.isArray(sig) && sig.length >= 2 && Number.isInteger(sig[0]) && sig[0] >= 1 && sig[0] <= 99 && [1, 2, 4, 8, 16].includes(sig[1]) ? [sig[0], sig[1]] : null);

  function loadDefault() {
    try {
      const raw = localStorage.getItem(DEFAULT_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null;
      /* a stored default edited by hand or from an older build: a name to show, tracks that are objects with a name
         (a null track threw while the list was drawn), a usable tempo and meter */
      const tracks = Array.isArray(parsed.tracks)
        ? parsed.tracks.filter((t) => t && typeof t === 'object').map((t) => Object.assign({}, t, { name: typeof t.name === 'string' && t.name ? t.name : 'Track' }))
        : (parsed.engineTemplate ? null : []);
      return Object.assign({}, parsed, {
        id: 'default',
        name: typeof parsed.name === 'string' && parsed.name.trim() ? parsed.name : 'Default Template',
        description: typeof parsed.description === 'string' ? parsed.description : '',
        tempo: goodTempo(parsed.tempo) || 120,
        timeSig: goodSig(parsed.timeSig) || [4, 4],
        tracks,
      });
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
        faderDb: Number.isFinite(t.faderDb) ? t.faderDb : 0,
        pan: Number.isFinite(t.pan) ? t.pan : 0,
        ioRouting: t.ioRouting ? Object.assign({}, t.ioRouting) : null,
        devices: Array.isArray(t.devices) ? t.devices.filter(Boolean).map((d) => ({ name: d.name, uri: d.uri, on: d.on !== false })) : [],
        sends: Array.isArray(t.sends) ? t.sends.filter(Boolean).map((s) => ({ name: s.name, db: s.db, postFader: s.postFader !== false })) : [],
      }));
    /* the session's meter is what the grid draws (js/tempogrid.js): a 3/4 session saved as 4/4 before */
    const sig = goodSig(sess.meter) || goodSig(sess.sig) || goodSig(sess.timeSig) || [4, 4];
    const useEngine = hasEngineTool('session_save_template');
    const tpl = {
      id: 'default',
      name: (sess.name ? sess.name + ' (Default)' : 'Default Template'),
      engineName: useEngine ? ENGINE_DEFAULT_NAME : null,
      engineTemplate: useEngine,
      description: useEngine
        ? 'Full engine default template (' + tracks.length + ' tracks, devices, routing & sends).'
        : 'Saved default template (' + tracks.length + ' tracks).',
      tempo: goodTempo(sess.tempo) || 120,
      timeSig: sig.slice(0, 2),
      tracks,
      savedAt: new Date().toISOString(),
    };
    const ok = saveDefault(tpl);
    if (useEngine) {
      saveEngineTemplate(ENGINE_DEFAULT_NAME, tpl.description, true).then(() => {
        if (HX.toast) HX.toast('Saved full current set as Default Template (with devices, routing & sends)', 3500);
      }).catch((err) => {
        if (HX.toast) HX.toast('Saved local default; engine template failed: ' + (err && err.message ? err.message : err), 4200);
      });
    } else if (HX.toast) {
      HX.toast(ok ? 'Saved current session as Default Template' : 'Could not save Default Template', 3500);
    }
    return ok ? tpl : null;
  }

  function applyTemplateLocal(tpl) {
    const S = HX.S || {};
    if (!S.session) S.session = {};
    S.session.name = (tpl.name || 'Template') + ' Session';
    if (goodTempo(tpl.tempo)) S.session.tempo = goodTempo(tpl.tempo);   /* a tempo of 0 or NaN would break every bar line */
    const sig = goodSig(tpl.timeSig);
    if (sig) {
      S.session.timeSig = sig.slice();
      S.session.sig = sig.slice();
      S.session.meter = sig.slice();                     /* what the grid and the bar ruler read */
    }
    const built = (tpl.tracks || []).filter((t) => t && typeof t === 'object').map((t, idx) => ({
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

  /* The starters are lists of tracks, not templates the engine knows: the new song gets their tempo, meter and tracks. */
  async function layOut(tpl) {
    const call = (tool, args) => HX.mcp.call(tool, args, { quiet: true });
    const bpm = goodTempo(tpl.tempo), sig = goodSig(tpl.timeSig);
    if (bpm && bpm !== 120) await call('tempo_set_points', { mode: 'replace-all', points: [{ bar: 1, beat: 1, bpm }] });
    if (sig && (sig[0] !== 4 || sig[1] !== 4)) await call('tempo_set_meter', { bar: 1, divisions_per_bar: sig[0], note_value: sig[1] });
    for (const t of tpl.tracks || []) {
      const r = await call('tracks_add', { type: t.kind === 'midi' ? 'midi' : 'audio', count: 1, name: t.name });
      const made = r && ((r.tracks && r.tracks[0]) || (r.created && ((r.created.routes && r.created.routes[0]) || r.created[0])) || r);
      const id = made && (made.id != null ? made.id : made.trackId);
      if (id != null && /^#[0-9a-f]{6}$/i.test(t.color || '')) await call('track_set_color', { track_id: String(id), color: t.color }).catch(() => {});
    }
    if (HX.loadFromEngine) await HX.loadFromEngine();
  }

  async function applyTemplate(tpl) {
    if (!tpl) return false;
    if (HX.api && HX.api.inApp && !HX.userMock && HX.startQuickNewProject) {
      const saved = tpl.engineTemplate && (tpl.engineName || tpl.name);
      /* beside the song that is open, not inside its folder; the unsaved-work question is asked there */
      const beside = HX.songParts ? HX.songParts.folder().replace(/[\\/][^\\/]*$/, '') : '';
      const made = await HX.startQuickNewProject({ name: tpl.name + ' Session', folder: beside || undefined, template: saved || undefined, silentToast: true });
      if (!made) return false;
      try {
        if (!saved) await layOut(tpl);
        if (HX.toast) HX.toast('New song from “' + tpl.name + '”.', 3500);
        return true;
      } catch (e) {
        if (HX.toast) HX.toast('The new song is open, but not all of “' + tpl.name + '” could be set up: ' + ((e && e.message) || e), 6000);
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
        const msg = (e && e.message) || String(e);
        if (HX.toast) HX.toast('Collect All and Save failed: ' + msg, 6000);
        return { ok: false, error: msg, copied: [], already_local: [], missing: [] };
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
    try { if (back && typeof back.focus === 'function' && (!document.contains || document.contains(back))) back.focus({ preventScroll: true }); } catch (e) {}
  }

  /* the engine's list is asked for once per opening: the redraw it causes must not ask again (each answer redrew the
     dialog, and each redraw asked the engine again, for as long as the dialog stayed open) */
  let refreshedThisOpen = false;
  function openModal() {
    if (!modalEl) refreshedThisOpen = false;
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
    const engItems = engineTemplatesCache.filter((et) => !(savedDef && savedDef.engineName && et.engineName === savedDef.engineName));
    const items = (savedDef ? [savedDef] : []).concat(engItems, STARTERS);
    if (hasEngineTool('session_list_templates') && !openModal._refreshing && !refreshedThisOpen) {
      openModal._refreshing = true;
      refreshedThisOpen = true;
      const shownBefore = engineTemplatesCache.map((t) => t.engineName).join('\n');
      listEngineTemplates().then((loaded) => {
        openModal._refreshing = false;
        /* redrawn only when the list changed: a redraw moves the keyboard back to the first row */
        if (modalEl && loaded && loaded.map((t) => t.engineName).join('\n') !== shownBefore) openModal();
      }).catch(() => { openModal._refreshing = false; });
    }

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
      meta.textContent = tpl.engineTemplate && !tpl.tracks
        ? 'Engine Template'
        : ((tpl.tempo || 120) + ' BPM · ' + (tpl.tracks ? tpl.tracks.length : 0) + ' trk');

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
      if (ev.key !== 'Escape' || !modalEl) return;
      /* the dialog takes its Escape: the panels and the transport under it (which listen on the page too) keep theirs */
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      if (typeof ev.stopPropagation === 'function') ev.stopPropagation();
      closeModal();
    }, true);
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', wireButtons);
    } else {
      wireButtons();
    }
  }

  HX.templates = {
    DEFAULT_KEY,
    ENGINE_DEFAULT_NAME,
    STARTERS,
    loadDefault,
    saveDefault,
    listEngineTemplates,
    saveEngineTemplate,
    snapshotCurrentAsDefault,
    applyTemplate,
    collectAll,
    openModal,
    open: openModal,
    closeModal,
    formatCollectSummary,
  };
})();
