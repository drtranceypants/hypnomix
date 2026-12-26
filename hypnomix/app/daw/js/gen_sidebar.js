/* HypnoDAW · Right-Side Generative AI Studio Sidebar (js/gen_sidebar.js)
   Provides:
     - Strict REAPER gate via GET /api/daw/remix/status (stays completely hidden for REAPER)
     - 3-tab right sidebar: Transform (Song-to-Dubstep Remixer), Compose (Compose view bridge), Engines (Local Synth & AI palette)
     - WebAudio preview audition for generated Dubstep drums, mono sub, wobble bass, atmospheric pad & risers
     - 1-click Apply to HypnoDAW (editable MIDI tracks + clips + automation, undoable) and Export Ableton .als */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const FALLBACK_GENRES = [
    { id: 'dubstep', label: 'Dubstep / EDM', enabled: true, coming_soon: false },
    { id: 'house', label: 'House / Deep House', enabled: true, coming_soon: false },
    { id: 'dnb', label: 'Drum & Bass', enabled: true, coming_soon: false },
    { id: 'lofi', label: 'Lo-Fi Chill', enabled: true, coming_soon: false },
    { id: 'synthwave', label: 'Synthwave / Retrowave', enabled: true, coming_soon: false },
    { id: 'trap', label: 'Trap / 808', enabled: true, coming_soon: false },
    { id: 'ambient', label: 'Ambient / Cinematic', enabled: true, coming_soon: false },
    { id: 'rock', label: 'Rock / Classic Rock', enabled: true, coming_soon: false },
    { id: 'alternative', label: 'Alternative / Indie Rock', enabled: true, coming_soon: false },
    { id: 'country', label: 'Country / Americana', enabled: true, coming_soon: false },
    { id: 'jazz', label: 'Jazz / Swing', enabled: true, coming_soon: false },
    { id: 'pop', label: 'Pop / Modern Pop', enabled: true, coming_soon: false },
    { id: 'rnb', label: 'R&B / Neo-Soul', enabled: true, coming_soon: false },
    { id: 'funk', label: 'Funk / Disco', enabled: true, coming_soon: false },
    { id: 'metal', label: 'Metal / Hard Rock', enabled: true, coming_soon: false },
    { id: 'hiphop', label: 'Hip-Hop / Boom-Bap', enabled: true, coming_soon: false },
  ];

  const FALLBACK_SUBSTYLES = [
    {
      id: 'melodic_chill',
      label: 'Chill / Atmospheric Melodic Dubstep',
      bpm: 140,
      desc: '140 BPM half-time, lush pads, long reverb washout, smooth Reese/sub, 80% original preservation.',
    },
    {
      id: 'deep_atmospheric',
      label: 'Deep / Minimal Dubstep',
      bpm: 140,
      desc: '140 BPM, heavy mono sub-bass, sparse rim/snare, dark resonant filter sweeps.',
    },
    {
      id: 'future_bass',
      label: 'Future Bass / Melodic Drop',
      bpm: 145,
      desc: '145 BPM, supersaw chord swells, heavy sidechain pump, vocal-friendly melodic drop.',
    },
    {
      id: 'heavy_brostep',
      label: 'Heavy / Brostep',
      bpm: 150,
      desc: '150 BPM, aggressive mid-bass wobbles/growls, punchy snare, high-energy drops.',
    },
  ];

  const ENGINE_MODES = [
    { id: 'daw_native', label: 'DAW-Native (MIDI+FX)' },
    { id: 'hybrid', label: 'Hybrid (DAW + AI FX)' },
    { id: 'audio_accompaniment', label: 'Audio AI (ACE-Step)' },
  ];

  const WOBBLE_RATES = ['1/4', '1/8', '1/8T', 'Dynamic'];

  const DRUM_GROOVE_MODES = [
    {
      id: 'match_user_drums',
      label: 'Match User Drums',
      desc: 'New drums and the sidechain follow the hits and the swing of your drum track. Nothing you played is moved.',
    },
    {
      id: 'ai_sets_groove',
      label: 'New Beat',
      desc: 'New drums play their own beat in the style you chose. Your drum tracks stay as you played them; with Live MIDI they step back by up to 3 dB in the drops.',
    },
  ];

  const DELIVERY_MODES = [
    {
      id: 'vst_stems',
      label: 'Pro VST3 Stems (Your Synths) ★',
      desc: 'Renders stems headlessly through a supported synth plug-in you have installed (the built-in synths if there is none) with strict key-lock, LUFS auto-blending & vocal pocket carving.',
    },
    {
      id: 'blended_stems',
      label: 'Fast DSP Stems',
      desc: 'Fast pure-DSP stems with strict key-lock, LUFS auto-blending & vocal pocket carving (no VST3 host required).',
    },
    {
      id: 'local_ai_audio',
      label: 'Local AI Audio (Experimental)',
      desc: 'Experimental local audio-conditioned AI model (MusicGen-Melody / ACE-Step 1.5 / Stable Audio) conditioned on your song audio. You install the model yourself; MusicGen-Melody downloads several GB on first use and its licence is non-commercial.',
    },
    {
      id: 'live_midi',
      label: 'Live MIDI + Synth Folders',
      desc: 'Creates editable MIDI tracks + foldable A/B folders of your installed synths (MPE where the synth supports it).',
    },
    {
      id: 'transform_existing_fx',
      label: 'Transform Existing Tracks (Insert FX)',
      desc: 'Transforms your existing bass, guitar, keys, vocals & drums with installed FX plugins (bass wobble/sub-split, reverb, gate, filter) — no new tracks added.',
    },
  ];

  const GENERATED_REMIX_TRACK_RX = /^(dubstep\s+drums|mono\s+sub-?bass|melodic\s+wobble\s+bass|wobble\s+bass|atmospheric\s+pad|risers?\s*(&|and)?\s*fx|ai\s+dubstep)/i;
  const DRUM_TRACK_RX = /drum|kick|snare|hat|perc|kit|beat|tom|cym/i;
  const VOCAL_TRACK_RX = /vox|vocal|lead|harm|choir|sing|backing/i;

  // Shown only until a scan answers: kinds of plug-in, not products. A scan lists what is really installed, by name.
  const DEFAULT_SYNTHS = [
    'Ableton Live 12 Suite',
    'Wavetable synth',
    'MPE synth',
    'Reverb',
    'Filter',
    'Gate / volume shaper',
  ];

  const DEFAULT_AI_MODELS = [
    'ACE-Step 1.5',
    'TangoFlux',
    'Stable Audio Open',
    'MusicGen-Melody',
  ];

  const ROOTS = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
  const SCALE_ID_TO_NAME = {
    major: 'Major', minor: 'Minor', dorian: 'Dorian', phrygian: 'Phrygian',
    lydian: 'Lydian', mixolydian: 'Mixolydian', harmonic_minor: 'Harmonic Minor',
    pent_minor: 'Pentatonic Minor', pent_major: 'Pentatonic Major', blues: 'Blues',
  };

  const CUSTOM_PRESETS_KEY = 'hx_gen_custom_presets_v1';

  /* The first one is what the sidebar opens with, and it is the app's starting taste (hypnomix/store/human_first.py):
     your own tracks stay and are heard, the timing is yours, and what is added stays light. */
  const BUILTIN_PRESETS = [
    {
      id: 'around_you',
      name: 'Around Your Playing ★',
      desc: 'Recommended: all your tracks stay, new layers follow your timing and sit lightly around you.',
      prefs: {
        drum_groove_mode: 'match_user_drums',
        delivery_mode: 'vst_stems',
        engine_mode: 'daw_native',
        preserve_amount: 80,
        keep_stems: { vocals: true, other: true, bass: true, drums: true },
        conform_tempo: false,
        auto_sections: true,
        risers_impacts: false,
        filter_sweep_intensity: 40,
        sidechain_pump: 30,
        wobble_rate: 'Dynamic',
        mpe_enabled: true,
        grouped_alternatives: true,
      },
    },
    {
      id: 'quick_melodic',
      name: 'New Beat & Bass',
      desc: 'A fresh beat and bass in the genre on an even grid, in place of yours. Your vocals and melody stay.',
      prefs: {
        drum_groove_mode: 'ai_sets_groove',
        delivery_mode: 'vst_stems',
        engine_mode: 'daw_native',
        preserve_amount: 80,
        keep_stems: { vocals: true, other: true, bass: false, drums: false },
        conform_tempo: false,
        auto_sections: true,
        risers_impacts: true,
        filter_sweep_intensity: 75,
        sidechain_pump: 65,
        wobble_rate: 'Dynamic',
        mpe_enabled: true,
        grouped_alternatives: true,
      },
    },
    {
      id: 'transform_fx_only',
      name: 'Transform My Tracks (FX)',
      desc: 'Keep your existing instruments & drums — adds genre-matched FX plugins directly onto your tracks.',
      prefs: {
        drum_groove_mode: 'match_user_drums',
        delivery_mode: 'transform_existing_fx',
        engine_mode: 'daw_native',
        preserve_amount: 100,
        keep_stems: { vocals: true, other: true, bass: true, drums: true },
        conform_tempo: false,
        auto_sections: true,
        risers_impacts: false,
        filter_sweep_intensity: 65,
        sidechain_pump: 45,
      },
    },
    {
      id: 'human_band_jam',
      name: 'Human Groove Backing',
      desc: 'Locks generated tracks to your live drum transients & swing while preserving your original feel.',
      prefs: {
        drum_groove_mode: 'match_user_drums',
        delivery_mode: 'live_midi',
        engine_mode: 'daw_native',
        preserve_amount: 85,
        keep_stems: { vocals: true, other: true, bass: false, drums: true },
        conform_tempo: false,
        auto_sections: true,
        risers_impacts: false,
        filter_sweep_intensity: 50,
        sidechain_pump: 35,
      },
    },
    {
      id: 'heavy_drop',
      name: 'High-Energy Drop',
      desc: 'Tighter AI Grid Time, heavier bass/sidechain pump, expressive risers & impacts.',
      prefs: {
        drum_groove_mode: 'ai_sets_groove',
        delivery_mode: 'vst_stems',
        engine_mode: 'daw_native',
        preserve_amount: 65,
        keep_stems: { vocals: true, other: false, bass: false, drums: false },
        conform_tempo: false,
        auto_sections: true,
        risers_impacts: true,
        filter_sweep_intensity: 90,
        sidechain_pump: 85,
        wobble_rate: '1/8',
        mpe_enabled: true,
        grouped_alternatives: true,
      },
    },
    {
      id: 'fast_sketch',
      name: 'Fast Sketch (No VSTs)',
      desc: 'Instant pure-DSP stems with zero external plugin setup required.',
      prefs: {
        drum_groove_mode: 'ai_sets_groove',
        delivery_mode: 'blended_stems',
        engine_mode: 'daw_native',
        preserve_amount: 80,
        keep_stems: { vocals: true, other: true, bass: false, drums: false },
        conform_tempo: false,
        auto_sections: true,
        risers_impacts: true,
        filter_sweep_intensity: 70,
        sidechain_pump: 55,
      },
    },
  ];

  const QUICK_TIMING_MODES = [
    { id: 'ai_sets_groove', label: 'AI Grid Time' },
    { id: 'match_user_drums', label: 'Human Groove' },
  ];

  const QUICK_SOURCE_MODES = [
    { id: 'vst_stems', label: 'AI Synth Stems' },
    { id: 'transform_existing_fx', label: 'Existing Track FX' },
    { id: 'live_midi', label: 'Live MIDI + Plugins' },
  ];

  const state = {
    initialized: false,
    allowed: false,
    disabledForDaw: null,
    activeDaw: 'ardour',
    open: false,
    tab: 'transform', // 'transform' | 'compose' | 'engines'
    status: null,
    busy: false,
    busyLabel: '',
    error: '',
    notice: '',
    exportResult: null,
    blueprint: null,
    remix: null,
    selectionGen: {
      start_bar: 1,
      end_bar: 4,
      role: 'drums',
      genre_preset: 'indie',
      num_takes: 3,
      follow_human_groove: true,
      include_midi: true,
      prompt: '',
      result: null,
      busy: false,
      error: '',
    },
    auditioning: false,
    activePresetId: 'around_you',
    savingPreset: false,
    presetDraftName: '',
    advancedOpen: false,
    customPresets: [],
    prefs: {
      genre: 'dubstep',
      substyle: 'melodic_chill',
      engine_mode: 'daw_native',
      preserve_amount: 80,
      keep_stems: {
        vocals: true,
        other: true,
        bass: true,
        drums: true,
      },
      target_bpm: 140,
      conform_tempo: false,
      drum_groove_mode: 'match_user_drums',
      auto_sections: true,
      risers_impacts: false,
      filter_sweep_intensity: 40,
      sidechain_pump: 30,
      wobble_rate: 'Dynamic',
      mpe_enabled: true,
      grouped_alternatives: true,
      delivery_mode: 'vst_stems',
    },
  };

  let audioCtx = null;
  let playTimers = [];
  let activeNodes = [];
  let keyListenerBound = false;
  let initPromise = null;

  /* ── DOM & API helpers ── */
  function $(sel) {
    return typeof document !== 'undefined' ? document.querySelector(sel) : null;
  }

  function h(tag, attrs, ...children) {
    if (HX.h && typeof HX.h === 'function') return HX.h(tag, attrs, ...children);
    const parts = tag.split('.');
    const el = document.createElement(parts[0] || 'div');
    if (parts.length > 1) el.className = parts.slice(1).join(' ');
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (k === 'text') el.textContent = v;
        else el.setAttribute(k, v === true ? '' : String(v));
      }
    }
    children.flat().forEach((c) => {
      if (c != null && c !== false) el.append(c.nodeType ? c : document.createTextNode(String(c)));
    });
    return el;
  }

  function authHeaders(extra) {
    const hdrs = Object.assign({}, extra || {});
    if (typeof window !== 'undefined' && window.HX_TOKEN && window.HX_TOKEN !== '__TOKEN__') {
      hdrs['X-Hypnomix'] = window.HX_TOKEN;
    }
    return hdrs;
  }

  async function apiGet(url) {
    if (HX.api && typeof HX.api.get === 'function') {
      return HX.api.get(url);
    }
    if (typeof fetch !== 'function') throw new Error('fetch unavailable');
    const res = await fetch(url, { headers: authHeaders() });
    // A body of `null` (or a non-object) parses fine but would crash the `data.x` reads below.
    const parsed = await res.json().catch(() => ({}));
    const data = parsed && typeof parsed === 'object' ? parsed : {};
    if (!res.ok && !data.disabled_for_daw) {
      throw new Error(data.error || ('HTTP ' + res.status));
    }
    return data;
  }

  async function apiPost(url, body) {
    if (HX.api && typeof HX.api.post === 'function') {
      return HX.api.post(url, body);
    }
    if (typeof fetch !== 'function') throw new Error('fetch unavailable');
    const res = await fetch(url, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(body || {}),
    });
    const parsed = await res.json().catch(() => ({}));
    const data = parsed && typeof parsed === 'object' ? parsed : {};
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || ('HTTP ' + res.status));
    }
    return data;
  }

  /* Whose Human Feel profile a request belongs to (human_feel.js owns the rule) */
  function contextIds() {
    if (HX.humanFeel && typeof HX.humanFeel.getContextIds === 'function') return HX.humanFeel.getContextIds();
    const sess = (HX.S && HX.S.session) || {};
    return {
      artist_id: String(sess.artist_id || 'default'),
      project_id: String(sess.path || sess.id || sess.name || 'default'),
    };
  }

  /* Bar length in quarter-note beats: 6/8 is 3, 7/8 is 3.5 */
  function beatsPerBar() {
    const m = HX.S && HX.S.session && HX.S.session.meter;
    const num = Array.isArray(m) && Number(m[0]) > 0 ? Number(m[0]) : 4;
    const den = Array.isArray(m) && Number(m[1]) > 0 ? Number(m[1]) : 4;
    return (num * 4) / den;
  }

  /* the song's own bars and beats: what new parts are written to. null while there is no song yet */
  function songGrid() {
    const tracks = (HX.S && HX.S.session && HX.S.session.tracks) || [];
    let end = 0;
    tracks.forEach((tr) => {
      if (!tr || tr.isMaster || tr.isReturn || isGeneratedRemixTrack(tr)) return;
      (Array.isArray(tr.clips) ? tr.clips : []).forEach((c) => {
        if (c && !c.generated) end = Math.max(end, (Number(c.start) || 0) + (Number(c.len) || 0));
      });
    });
    return end > 0 && HX.songParts ? HX.songParts.grid(end, { minBars: 8 }) : null;
  }
  /* recordings keep the tempo they were played in: new parts go to theirs, never the other way round */
  function hasRecordings() {
    const tracks = (HX.S && HX.S.session && HX.S.session.tracks) || [];
    return tracks.some((tr) => tr && HX.songParts && HX.songParts.kindOf(tr) === 'audio' && !isGeneratedRemixTrack(tr)
      && Array.isArray(tr.clips) && tr.clips.length > 0);
  }
  const conforms = () => !!state.prefs.conform_tempo && !hasRecordings();

  function getSessionContext() {
    const S = HX.S || {};
    const sess = S.session || {};
    const grid = songGrid();
    const bpm = grid ? grid.bpm : (Number.isFinite(sess.tempo) && sess.tempo > 0 ? Math.round(sess.tempo * 100) / 100 : 120);
    let root = 'A';
    let scale = 'Minor';
    if (HX.getSongKey && typeof HX.getSongKey === 'function') {
      const k = HX.getSongKey() || {};
      if (typeof k.root === 'number') root = ROOTS[((k.root % 12) + 12) % 12] || 'A';
      else if (typeof k.root === 'string' && k.root) root = k.root;
      if (k.scaleId && SCALE_ID_TO_NAME[k.scaleId]) scale = SCALE_ID_TO_NAME[k.scaleId];
      else if (typeof k.scale === 'string' && k.scale) scale = k.scale;
    }
    const beats = Number.isFinite(sess.lengthBeats) && sess.lengthBeats >= 16 ? sess.lengthBeats : 64;
    const bars = grid ? grid.bars : Math.max(8, Math.min(384, Math.ceil(beats / 4)));
    return {
      bpm,
      root,
      scale,
      bars,
      session_name: sess.name || '',
      audio_path: sess.audioPath || sess.sourcePath || '',
      daw: state.activeDaw || 'ardour',
    };
  }

  function normalizeGenres() {
    const raw = state.status && state.status.genres;
    if (!raw) return FALLBACK_GENRES;
    if (Array.isArray(raw)) {
      return raw.map((g) => ({
        id: g.id || g.key || String(g),
        label: g.label || g.name || g.id || String(g),
        enabled: g.enabled !== false && !g.coming_soon,
        coming_soon: !!g.coming_soon || g.enabled === false,
        substyles: g.substyles || null,
      }));
    }
    if (typeof raw === 'object') {
      return Object.keys(raw).map((k) => {
        const g = raw[k] || {};
        return {
          id: k,
          label: g.label || g.name || k,
          enabled: g.enabled !== false && !g.coming_soon,
          coming_soon: !!g.coming_soon || g.enabled === false,
          substyles: g.substyles || null,
        };
      });
    }
    return FALLBACK_GENRES;
  }

  function normalizeSubstyles() {
    const genres = normalizeGenres();
    const cur = genres.find((g) => g.id === state.prefs.genre);
    const raw = cur && cur.substyles;
    if (!raw) return FALLBACK_SUBSTYLES;
    if (Array.isArray(raw) && raw.length) {
      return raw.map((s) => ({
        id: s.id || s.key,
        label: s.label || s.name || s.id,
        bpm: s.bpm || s.target_bpm || 140,
        desc: s.description || s.desc || '',
      }));
    }
    if (typeof raw === 'object' && Object.keys(raw).length) {
      return Object.keys(raw).map((k) => {
        const s = raw[k] || {};
        return {
          id: k,
          label: s.label || s.name || k,
          bpm: s.bpm || s.target_bpm || 140,
          desc: s.description || s.desc || '',
        };
      });
    }
    return FALLBACK_SUBSTYLES;
  }

  function normalizePaletteEntries(raw, fallbackNames) {
    if (!raw) {
      return fallbackNames.map((name) => ({ name, available: false, detail: 'Not scanned' }));
    }
    if (Array.isArray(raw)) {
      return raw.map((item) => {
        if (typeof item === 'string') return { name: item, available: true, detail: 'Installed' };
        const avail = !!(item.installed || item.available || item.ready || item.present);
        return {
          name: item.name || item.label || item.id || 'Unknown',
          available: avail,
          detail: item.detail || item.path || (avail ? 'Ready' : 'Not found'),
        };
      });
    }
    if (typeof raw === 'object') {
      return Object.keys(raw).map((k) => {
        const v = raw[k];
        if (typeof v === 'boolean') {
          return { name: k, available: v, detail: v ? 'Installed' : 'Not found' };
        }
        const avail = !!(v && (v.installed || v.available || v.ready || v.present));
        return {
          name: (v && (v.name || v.label)) || k,
          available: avail,
          detail: (v && (v.detail || v.status || v.path)) || (avail ? 'Ready' : 'Not found'),
        };
      });
    }
    return fallbackNames.map((name) => ({ name, available: false, detail: 'Not found' }));
  }

  /* ── Strict REAPER Gate & Visibility Sync ── */
  function syncVisibility() {
    const app = $('#app');
    const sidebar = $('#genSidebar');
    const tog = $('#togGenSidebar');
    const viewItem = $('#btnViewToggleGenSidebar');

    if (!state.allowed || state.disabledForDaw === 'reaper') {
      state.open = false;
      if (sidebar) sidebar.hidden = true;
      if (tog) {
        tog.hidden = true;
        tog.classList.remove('on');
        tog.setAttribute('aria-pressed', 'false');
      }
      if (viewItem) viewItem.hidden = true;
      if (app) app.classList.remove('gen-open');
      return;
    }

    if (tog) {
      tog.hidden = false;
      tog.classList.toggle('on', state.open);
      tog.setAttribute('aria-pressed', state.open ? 'true' : 'false');
    }
    if (viewItem) {
      viewItem.hidden = false;
      viewItem.classList.toggle('on', state.open);
    }
    if (sidebar) sidebar.hidden = !state.open;
    if (app) app.classList.toggle('gen-open', state.open);
  }

  function openSidebar() {
    if (!state.allowed || state.disabledForDaw === 'reaper') return false;
    state.open = true;
    if (HX.prefs && HX.prefs.set) HX.prefs.set('genSidebarOpen', true);
    syncVisibility();
    render();
    return true;
  }

  function closeSidebar() {
    stopAudition(false);
    // Hiding a panel that holds keyboard focus strands focus on <body> (Safari) or an invisible
    // control: hand it back to the toolbar toggle so keyboard users keep their place.
    const sidebar = $('#genSidebar');
    const active = typeof document !== 'undefined' ? document.activeElement : null;
    const hadFocus = !!(sidebar && active && typeof sidebar.contains === 'function' && sidebar.contains(active));
    state.open = false;
    if (HX.prefs && HX.prefs.set) HX.prefs.set('genSidebarOpen', false);
    syncVisibility();
    if (hadFocus) {
      const tog = $('#togGenSidebar');
      if (tog && !tog.hidden && typeof tog.focus === 'function') { try { tog.focus(); } catch (_) {} }
    }
    return true;
  }

  function toggleSidebar() {
    if (!state.allowed || state.disabledForDaw === 'reaper') return false;
    return state.open ? closeSidebar() : openSidebar();
  }

  function setTab(tab) {
    if (!['transform', 'compose', 'engines'].includes(tab)) return;
    state.tab = tab;
    render();
  }

  /* ── WebAudio Dubstep Preview Audition ── */
  function stopAudition(closeCtx) {
    playTimers.forEach((t) => clearTimeout(t));
    playTimers = [];
    activeNodes.forEach((n) => {
      try { n.stop && n.stop(); n.disconnect && n.disconnect(); } catch (_) {}
    });
    activeNodes = [];
    if (closeCtx && audioCtx) {
      try {
        const pr = audioCtx.close();
        if (pr && typeof pr.catch === 'function') pr.catch(() => {});
      } catch (_) {}
      audioCtx = null;
    }
    if (state.auditioning) {
      state.auditioning = false;
      render();
    }
  }

  function ensureAudioCtx() {
    if (audioCtx && audioCtx.state === 'closed') audioCtx = null;
    if (!audioCtx && typeof window !== 'undefined') {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) {
        try { audioCtx = new AC(); } catch (_) { audioCtx = null; }
      }
    }
    // Safari 15.6 uses 'interrupted' (not 'suspended') after an audio-session interruption.
    // resume() returns a promise: a sync try/catch alone leaves its rejection unhandled.
    if (audioCtx && (audioCtx.state === 'suspended' || audioCtx.state === 'interrupted') && typeof audioCtx.resume === 'function') {
      try {
        const pr = audioCtx.resume();
        if (pr && typeof pr.catch === 'function') pr.catch(() => {});
      } catch (_) {}
    }
    return audioCtx;
  }

  function midiToHz(m) {
    return 440 * Math.pow(2, (m - 69) / 12);
  }

  function scheduleDrum(ctx, dest, pitch, when, vel) {
    const g = (vel / 127) * 0.28;
    if (pitch === 36) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(145, when);
      osc.frequency.exponentialRampToValueAtTime(40, when + 0.14);
      gain.gain.setValueAtTime(g * 1.45, when);
      gain.gain.exponentialRampToValueAtTime(0.001, when + 0.24);
      osc.connect(gain); gain.connect(dest);
      osc.start(when); osc.stop(when + 0.26);
      activeNodes.push(osc, gain);
    } else if (pitch === 38 || pitch === 39) {
      const len = Math.floor(ctx.sampleRate * 0.16);
      const buf = ctx.createBuffer(1, len, ctx.sampleRate);
      const d = buf.getChannelData(0);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.exp(-i / (len * 0.35));
      const src = ctx.createBufferSource(); src.buffer = buf;
      const flt = ctx.createBiquadFilter(); flt.type = 'bandpass'; flt.frequency.value = 1350;
      const gain = ctx.createGain();
      gain.gain.setValueAtTime(g * 1.0, when);
      gain.gain.exponentialRampToValueAtTime(0.001, when + 0.16);
      src.connect(flt); flt.connect(gain); gain.connect(dest);
      src.start(when); src.stop(when + 0.17);
      activeNodes.push(src, flt, gain);
    } else {
      const dur = pitch === 49 ? 0.42 : 0.06;
      const len = Math.floor(ctx.sampleRate * dur);
      const buf = ctx.createBuffer(1, len, ctx.sampleRate);
      const d = buf.getChannelData(0);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.exp(-i / (len * 0.3));
      const src = ctx.createBufferSource(); src.buffer = buf;
      const flt = ctx.createBiquadFilter(); flt.type = 'highpass'; flt.frequency.value = 7200;
      const gain = ctx.createGain();
      gain.gain.setValueAtTime(g * 0.42, when);
      gain.gain.exponentialRampToValueAtTime(0.001, when + dur);
      src.connect(flt); flt.connect(gain); gain.connect(dest);
      src.start(when); src.stop(when + dur + 0.02);
      activeNodes.push(src, flt, gain);
    }
  }

  function scheduleSynthNote(ctx, dest, role, pitch, when, durSec, vel, bpm) {
    const g = (vel / 127) * (role === 'sub' ? 0.28 : (role === 'wobble' ? 0.22 : 0.16));
    const baseFreq = midiToHz(pitch);

    if (role === 'sub' || role === 'wobble') {
      const osc = ctx.createOscillator();
      const flt = ctx.createBiquadFilter();
      const gain = ctx.createGain();
      osc.frequency.setValueAtTime(baseFreq, when);

      if (role === 'sub') {
        osc.type = 'sine';
        flt.type = 'lowpass';
        flt.frequency.setValueAtTime(140, when);
      } else {
        osc.type = 'sawtooth';
        flt.type = 'lowpass';
        const baseCut = 260 + (state.prefs.filter_sweep_intensity / 100) * 1400;
        flt.frequency.setValueAtTime(baseCut, when);
        flt.Q.value = 4.5;
        const lfo = ctx.createOscillator();
        const lfoGain = ctx.createGain();
        const beatSec = 60 / (bpm || 140);
        const div = state.prefs.wobble_rate === '1/4' ? 1 : (state.prefs.wobble_rate === '1/8T' ? 3 : 2);
        lfo.frequency.value = div / beatSec;
        lfoGain.gain.value = baseCut * 0.65;
        lfo.connect(lfoGain); lfoGain.connect(flt.frequency);
        lfo.start(when); lfo.stop(when + durSec + 0.05);
        activeNodes.push(lfo, lfoGain);
      }

      gain.gain.setValueAtTime(0.001, when);
      gain.gain.linearRampToValueAtTime(g, when + Math.min(0.04, durSec * 0.25));
      gain.gain.exponentialRampToValueAtTime(0.001, when + Math.max(0.08, durSec));
      osc.connect(flt); flt.connect(gain); gain.connect(dest);
      osc.start(when); osc.stop(when + Math.max(0.1, durSec + 0.04));
      activeNodes.push(osc, flt, gain);
      return;
    }

    // Supersaw / Atmospheric Pad: 3 detuned sawtooth oscillators (+8 / 0 / -8 cents) through a sweeping low-pass filter
    const flt = ctx.createBiquadFilter();
    const gain = ctx.createGain();
    flt.type = 'lowpass';
    flt.Q.value = 1.4;
    const sweepStart = 620;
    const sweepPeak = 2200 + (Number(state.prefs.filter_sweep_intensity || 75) / 100) * 2000;
    flt.frequency.setValueAtTime(sweepStart, when);
    flt.frequency.exponentialRampToValueAtTime(sweepPeak, when + Math.max(0.08, durSec * 0.65));
    flt.frequency.exponentialRampToValueAtTime(Math.max(420, sweepStart * 0.9), when + Math.max(0.12, durSec));

    gain.gain.setValueAtTime(0.001, when);
    gain.gain.linearRampToValueAtTime(g * 0.42, when + Math.min(0.06, durSec * 0.28));
    gain.gain.exponentialRampToValueAtTime(0.001, when + Math.max(0.1, durSec));
    flt.connect(gain);
    gain.connect(dest);
    activeNodes.push(flt, gain);

    const detunes = [-8, 0, 8];
    detunes.forEach((cents) => {
      const osc = ctx.createOscillator();
      osc.type = 'sawtooth';
      osc.frequency.setValueAtTime(baseFreq, when);
      if (osc.detune && typeof osc.detune.setValueAtTime === 'function') {
        osc.detune.setValueAtTime(cents, when);
      }
      osc.connect(flt);
      osc.start(when);
      osc.stop(when + Math.max(0.12, durSec + 0.05));
      activeNodes.push(osc);
    });
  }

  function auditionRemix() {
    if (state.auditioning) {
      stopAudition(false);
      return;
    }
    if (!state.remix || !Array.isArray(state.remix.tracks) || !state.remix.tracks.length) {
      HX.toast && HX.toast('Build a remix first to audition', 1800);
      return;
    }
    const ctx = ensureAudioCtx();
    if (!ctx) {
      HX.toast && HX.toast('WebAudio unavailable in this browser', 2000);
      return;
    }
    stopAudition(false);
    const bpmRaw = Number(state.remix.target_bpm || state.remix.bpm || state.prefs.target_bpm || 140);
    // A NaN/0/negative tempo from a bad remix payload would make every scheduled time NaN/Infinity
    // and WebAudio throws on the first setValueAtTime.
    const bpm = Number.isFinite(bpmRaw) && bpmRaw >= 20 && bpmRaw <= 999 ? bpmRaw : 140;
    const secPerBeat = 60 / bpm;
    const now = ctx.currentTime + 0.05;

    // Jump to 2 bars before the first Drop so audition previews Buildup -> Drop (not just the quiet Intro)
    const sections = state.remix.sections || (state.remix.blueprint && state.remix.blueprint.sections) || (state.blueprint && state.blueprint.sections) || [];
    const dropSec = sections.find((s) => String(s.kind || s.role || s.label || s.name || '').toLowerCase().includes('drop'));
    const dropStartBeat = dropSec ? HX.songParts.section(dropSec).from : 0;
    const previewStartBeat = Math.max(0, dropStartBeat >= 8 ? dropStartBeat - 8 : dropStartBeat);
    const previewBeats = 24; // 6 bars: 2 bars buildup + 4 bars full drop
    const previewEndBeat = previewStartBeat + previewBeats;

    const master = ctx.createGain();
    master.gain.value = 0.85;
    master.connect(ctx.destination);
    activeNodes.push(master);

    // Synthesize white-noise filter riser sweep across the buildup window if risers are enabled
    if (state.prefs.risers_impacts && dropStartBeat > previewStartBeat) {
      const riserDur = Math.max(0.5, (dropStartBeat - previewStartBeat) * secPerBeat);
      const len = Math.floor(ctx.sampleRate * riserDur);
      const buf = ctx.createBuffer(1, len, ctx.sampleRate);
      const d = buf.getChannelData(0);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1);
      const src = ctx.createBufferSource(); src.buffer = buf;
      const flt = ctx.createBiquadFilter(); flt.type = 'bandpass'; flt.Q.value = 2.8;
      flt.frequency.setValueAtTime(220, now);
      flt.frequency.exponentialRampToValueAtTime(5400, now + riserDur);
      const rg = ctx.createGain();
      rg.gain.setValueAtTime(0.005, now);
      rg.gain.exponentialRampToValueAtTime(0.18, now + riserDur);
      rg.gain.exponentialRampToValueAtTime(0.001, now + riserDur + 0.08);
      src.connect(flt); flt.connect(rg); rg.connect(master);
      src.start(now); src.stop(now + riserDur + 0.1);
      activeNodes.push(src, flt, rg);
    }

    state.remix.tracks.forEach((tr) => {
      const name = String(tr.name || tr.role || '').toLowerCase();
      const isDrum = name.includes('drum') || tr.role === 'drums';
      const role = name.includes('sub') ? 'sub' : (name.includes('wobble') || name.includes('bass') ? 'wobble' : 'pad');
      (tr.notes || []).forEach((n) => {
        const st = Number(n.start || 0);
        if (st < previewStartBeat || st >= previewEndBeat) return;
        const when = now + (st - previewStartBeat) * secPerBeat;
        const durSec = Math.max(0.08, Number(n.dur || 0.5) * secPerBeat);
        const vel = Number(n.vel || 100);
        const pitch = Number(n.pitch || 60);
        if (isDrum) scheduleDrum(ctx, master, pitch, when, vel);
        else scheduleSynthNote(ctx, master, role, pitch, when, durSec, vel, bpm);
      });
    });

    state.auditioning = true;
    render();
    const totalMs = Math.round(previewBeats * secPerBeat * 1000) + 250;
    playTimers.push(setTimeout(() => stopAudition(false), totalMs));
  }

  /* ── Backend Actions ── */
  async function refreshStatus() {
    try {
      const data = await apiGet('/api/daw/remix/status');
      state.status = data || {};
      state.activeDaw = (HX.mcp && HX.mcp.connected) ? 'ardour' : (data.active_daw || 'ardour');
      state.disabledForDaw = data.disabled_for_daw || null;
      state.allowed = !(data.disabled_for_daw === 'reaper' || data.allowed === false);

      if (data.default_substyle && !state.initialized) {
        state.prefs.substyle = data.default_substyle;
      }
      if (data.defaults && !state.initialized) {
        if (Number.isFinite(data.defaults.target_bpm)) state.prefs.target_bpm = data.defaults.target_bpm;
        if (Number.isFinite(data.defaults.preserve_amount)) state.prefs.preserve_amount = data.defaults.preserve_amount;
      }
      /* a line of the starting taste that is switched off under Memory & Tastes is off here too */
      const start = (data.start && data.start.settings) || null;
      if (start && !state.initialized && state.activePresetId === BUILTIN_PRESETS[0].id) {
        if (start.drum_groove_mode) state.prefs.drum_groove_mode = start.drum_groove_mode;
        if (start.keep_stems) Object.assign(state.prefs.keep_stems, start.keep_stems);
        const first = BUILTIN_PRESETS[0].prefs;
        if (state.prefs.drum_groove_mode !== first.drum_groove_mode || Object.keys(first.keep_stems).some((k) => !state.prefs.keep_stems[k])) state.activePresetId = '';
      }
      if (state.allowed && !state.initialized) {
        const savedOpen = HX.prefs && HX.prefs.get ? !!HX.prefs.get('genSidebarOpen', false) : false;
        state.open = savedOpen;
      }
      state.initialized = true;
      syncVisibility();
      if (state.open) render();
      return data;
    } catch (err) {
      // Fail closed if status endpoint explicitly fails — keep sidebar hidden until allowed
      state.status = null;
      state.allowed = false;
      syncVisibility();
      return null;
    }
  }

  function isGeneratedRemixTrack(tr) {
    if (!tr) return false;
    if (String(tr.id || '').startsWith('gen_remix_')) return true;
    if (GENERATED_REMIX_TRACK_RX.test(String(tr.name || '').trim())) return true;
    if (Array.isArray(tr.clips) && tr.clips.length > 0 && tr.clips.every((c) => c && c.generated)) return true;
    return false;
  }

  const PRIMARY_HARMONIC_RX = /(bass|piano|keys?|rhodes|wurli|organ|guitar|gtr|acoustic)/i;

  function classifyAudioTrack(tr) {
    const name = String((tr && tr.name) || '');
    if (DRUM_TRACK_RX.test(name)) return 'drum';
    if (PRIMARY_HARMONIC_RX.test(name)) return 'primary_harmonic';
    if (VOCAL_TRACK_RX.test(name)) return 'vocal';
    return 'fallback_harmonic';
  }

  /* what the song plays, for the scan and the render: `host_mix` is every clip that is heard (HX.songParts), the lists name
     its files by what the track is */
  async function collectSessionAudioSources() {
    const sess = (HX.S && HX.S.session) || {};
    const tracks = Array.isArray(sess.tracks) ? sess.tracks : [];
    const bpm = Number.isFinite(sess.tempo) && sess.tempo > 0 ? Math.round(sess.tempo * 100) / 100 : 120;
    const grid = songGrid();
    const own = { skip: isGeneratedRemixTrack, isCopy: (tr, cl) => !!cl.generated, grid };
    const host_mix = await HX.songParts.clips(tracks, Object.assign({ sr: Number(sess.sampleRate || sess.sr) || 48000, bpm }, own));
    const files = { primary_harmonic: [], fallback_harmonic: [], drum: [], vocal: [] };
    host_mix.forEach((e) => {
      files[classifyAudioTrack(e)].push({ path: e.path, start_sec: Math.round(e.start_s * 1000) / 1000, name: e.name });
    });
    const harmonic_paths = files.primary_harmonic.length ? files.primary_harmonic : files.fallback_harmonic;

    /* A bass line alone cannot tell C/E from Em, so a "Bass" MIDI track never hides the Pad/Strings/Synth MIDI tracks:
       only a chord track (piano, keys, guitar...) or a recorded one does. */
    const notes = await HX.songParts.notes(tracks, Object.assign({ bucket: (tr) => {
      const b = classifyAudioTrack(tr);
      return b === 'drum' ? 'drums' : (b !== 'primary_harmonic' ? 'other' : (/bass/i.test(String(tr.name || '')) ? 'bass' : 'chords'));
    } }, own));
    const chords = notes.chords || [];
    const harmonic_midi_notes = chords.concat(notes.bass || [], chords.length || files.primary_harmonic.length ? [] : notes.other || []);
    return { harmonic_paths, drum_paths: files.drum, vocal_paths: files.vocal, host_mix, harmonic_midi_notes,
      drum_midi_notes: notes.drums || [], bpm: grid ? Math.round(grid.bpm * 100) / 100 : bpm, song_beats: (grid && grid.beats) || undefined, session_dir: HX.songParts.folder() };
  }

  function buildPayload() {
    const ctx = getSessionContext();
    const bp = state.blueprint || {};
    return {
      genre: state.prefs.genre,
      substyle: state.prefs.substyle,
      engine_mode: state.prefs.engine_mode,
      preserve_amount: Number(state.prefs.preserve_amount),
      keep_stems: Object.assign({}, state.prefs.keep_stems),
      target_bpm: conforms() ? (Number(state.prefs.target_bpm) || 140) : Number(bp.bpm || ctx.bpm || 140),
      conform_tempo: conforms(),
      drum_groove_mode: state.prefs.drum_groove_mode || 'match_user_drums',
      auto_sections: !!state.prefs.auto_sections,
      risers_impacts: !!state.prefs.risers_impacts,
      filter_sweep_intensity: Number(state.prefs.filter_sweep_intensity),
      sidechain_pump: Number(state.prefs.sidechain_pump),
      wobble_rate: state.prefs.wobble_rate,
      mpe_enabled: !!state.prefs.mpe_enabled,
      grouped_alternatives: !!state.prefs.grouped_alternatives,
      bpm: bp.bpm || ctx.bpm,
      root: bp.root || ctx.root,
      scale: bp.scale || ctx.scale,
      bars: bp.bars || ctx.bars,
      sections: bp.sections || undefined,
      chords: bp.chords || undefined,
      bar_chords: bp.bar_chords || undefined,
      half_bar_chords: bp.half_bar_chords || undefined,
      downbeat_offset_sec: bp.downbeat_offset_sec != null ? bp.downbeat_offset_sec : undefined,
      bass_midi_notes: bp.bass_midi_notes || undefined,
      drum_groove: bp.drum_groove || undefined,
      song_beats: (songGrid() || {}).beats || undefined,
      audio_path: ctx.audio_path || undefined,
      daw: state.activeDaw || 'ardour',
      daw_target: state.activeDaw === 'live' ? 'ableton' : 'studio',
    };
  }

  async function analyzeSong() {
    if (!state.allowed || state.busy) return null;
    state.busy = true;
    state.busyLabel = 'Scanning session audio & harmony…';
    state.error = '';
    state.notice = '';
    render();
    try {
      const ctx = getSessionContext();
      const sources = await collectSessionAudioSources();
      const realBpm = sources.bpm || ctx.bpm;
      const res = await apiPost('/api/daw/remix/analyze', {
        bpm: realBpm,
        target_bpm: Number(state.prefs.target_bpm) || 140,
        conform_tempo: conforms(),
        root: ctx.root,
        scale: ctx.scale,
        bars: ctx.bars,
        audio_path: ctx.audio_path || undefined,
        harmonic_paths: sources.harmonic_paths,
        drum_paths: sources.drum_paths,
        vocal_paths: sources.vocal_paths.length ? sources.vocal_paths : undefined,
        host_mix: sources.host_mix.length ? sources.host_mix : undefined,
        song_beats: sources.song_beats,
        harmonic_midi_notes: sources.harmonic_midi_notes && sources.harmonic_midi_notes.length ? sources.harmonic_midi_notes : undefined,
        drum_midi_notes: sources.drum_midi_notes && sources.drum_midi_notes.length ? sources.drum_midi_notes : undefined,
        session_dir: sources.session_dir || undefined,
        auto_sections: !!state.prefs.auto_sections,
        daw: state.activeDaw || 'ardour',
      });
      if (!res || typeof res !== 'object') throw new Error('Analysis returned an empty response');
      state.blueprint = (res.blueprint && typeof res.blueprint === 'object') ? res.blueprint : res;
      const scannedTag = state.blueprint.detected_from_audio ? ' (Audio-Scanned)'
        : (res.source === 'metadata' ? ' (no chords found to listen to: the session\'s own settings)' : '');
      state.notice = 'Analyzed ' + (state.blueprint.bars || ctx.bars) + ' bars · '
        + (state.blueprint.root || ctx.root) + ' ' + (state.blueprint.scale || ctx.scale)
        + ' @ ' + (state.blueprint.bpm || realBpm) + ' BPM' + scannedTag + '.';
      return state.blueprint;
    } catch (err) {
      state.error = err && err.message ? err.message : 'Analysis failed';
      return null;
    } finally {
      state.busy = false;
      state.busyLabel = '';
      render();
    }
  }

  async function buildRemix() {
    if (!state.allowed || state.busy) return null;
    stopAudition(false);
    state.busy = true;
    state.busyLabel = 'Building Dubstep remix…';
    state.error = '';
    state.notice = '';
    state.exportResult = null;
    render();
    try {
      const res = await apiPost('/api/daw/remix/build', buildPayload());
      if (!res || typeof res !== 'object') throw new Error('Remix build returned an empty response');
      state.remix = res;
      if (res.blueprint && !state.blueprint) state.blueprint = res.blueprint;
      const trCount = Array.isArray(res.tracks) ? res.tracks.length : 0;
      state.notice = 'Built ' + trCount + ' editable MIDI track' + (trCount === 1 ? '' : 's')
        + ' (' + state.prefs.substyle + ' · ' + (res.target_bpm || state.prefs.target_bpm) + ' BPM).';
      return res;
    } catch (err) {
      state.error = err && err.message ? err.message : 'Remix build failed';
      return null;
    } finally {
      state.busy = false;
      state.busyLabel = '';
      render();
    }
  }

  /* the notes as the engine takes them: at the bar and beat of the session where each one sounds. A remix counts beats of
     its own steady tempo from the song's first whole bar; the session's bars follow its tempo map. */
  /* the notes of a generated part for a clip that begins at the song's first whole bar (grid), or at bar 1 of a song that
     takes the generated part's own tempo (no grid) */
  function _notesForEngine(notes, channel, drums, grid) {
    const music = (b, d) => (grid ? grid.music(b, d) : d);
    return HX.songParts.noteImport((notes || []).map((n) => {
      const start = Math.max(0, Number(n.start != null ? n.start : (n.t || 0)));
      const dur = Number(n.dur != null ? n.dur : (n.len || 0.5));
      return {
        t: music(0, start),
        len: Math.max(0.0625, music(start, dur)),
        note: n.pitch,
        vel: n.vel != null ? n.vel : 96,
        channel: n.channel,
      };
    }), { channel, drums });
  }

  function _escapeRx(str) {
    return String(str || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function _findAvailablePlugin(availList, patterns) {
    if (!Array.isArray(availList) || !availList.length) return null;
    for (let pi = 0; pi < patterns.length; pi++) {
      const rx = patterns[pi];
      const hit = availList.find((p) => rx.test(String(p.name || p.label || '')));
      if (hit) return hit;
    }
    return null;
  }

  function _findPluginByName(availList, pluginName) {
    if (!pluginName || !Array.isArray(availList) || !availList.length) return null;
    const norm = String(pluginName).trim();
    if (!norm) return null;
    const exactRx = new RegExp('^' + _escapeRx(norm) + '$', 'i');
    const flexRx = new RegExp(_escapeRx(norm).replace(/[\s-]+/g, '[\\s-]*'), 'i');
    return availList.find((p) => exactRx.test(String(p.name || p.label || '')))
      || availList.find((p) => flexRx.test(String(p.name || p.label || '')))
      || null;
  }

  function _findPluginFromPalette(availList, selectedChain, roleKeys, fallbackPatterns) {
    if (selectedChain && typeof selectedChain === 'object') {
      for (let i = 0; i < roleKeys.length; i++) {
        const entry = selectedChain[roleKeys[i]];
        const pname = entry && (entry.plugin || entry.name);
        if (pname) {
          const hit = _findPluginByName(availList, pname);
          if (hit) return hit;
        }
      }
    }
    return _findAvailablePlugin(availList, fallbackPatterns || []);
  }

  function _resolveTrackId(res) {
    if (!res || typeof res !== 'object') return null;
    if (res.trackId != null) return res.trackId;
    if (res.track_id != null) return res.track_id;
    if (res.id != null) return res.id;
    if (res.routeId != null) return res.routeId;
    if (res.route_id != null) return res.route_id;
    if (res.track && res.track.id != null) return res.track.id;
    if (res.route && res.route.id != null) return res.route.id;
    if (res.created && res.created.route && res.created.route.id != null) return res.created.route.id;
    if (res.created && Array.isArray(res.created.routes) && res.created.routes[0] && res.created.routes[0].id != null) {
      return res.created.routes[0].id;
    }
    return null;
  }

  function _resolveProcessorId(res) {
    if (!res || typeof res !== 'object') return null;
    if (res.instrument && res.instrument.processorId != null) return res.instrument.processorId;
    if (res.instrument && res.instrument.processor_id != null) return res.instrument.processor_id;
    if (res.processorId != null) return res.processorId;
    if (res.processor_id != null) return res.processor_id;
    if (res.created && res.created.instrument && res.created.instrument.processorId != null) {
      return res.created.instrument.processorId;
    }
    if (res.created && res.created.instrument && res.created.instrument.processor_id != null) {
      return res.created.instrument.processor_id;
    }
    return null;
  }

  function _warnPush(warnings, msg) {
    warnings.push(msg);
    if (HX.log && typeof HX.log === 'function') HX.log('warn', 'genSidebar · ' + msg);
  }

  // The kit the plan chose for this style, the same one the drums are played on when they come as audio.
  async function _fetchDrumKit(warnings, drumTrack) {
    const chosen = drumTrack && drumTrack.drum_kit ? ['gen:drums:' + drumTrack.drum_kit] : [];
    const candidates = chosen.concat('gen:kit:clean');
    for (let i = 0; i < candidates.length; i++) {
      try {
        const info = await apiPost('/api/daw/sounds/kit', { id: candidates[i] });
        if (info && info.path) return info;
      } catch (_) {}
    }
    // Fallback: discover a built-in kit id from POST /api/daw/sounds/list
    try {
      const cat = await apiPost('/api/daw/sounds/list', {});
      const items = (cat && (cat.items || cat.kits || cat.drums)) || [];
      const kitItem = Array.isArray(items)
        ? items.find((it) => it && typeof it.id === 'string' && it.id.startsWith('gen:kit:'))
        : null;
      const info = await apiPost('/api/daw/sounds/kit', kitItem ? { id: kitItem.id } : {});
      if (info && info.path) return info;
    } catch (err) {
      _warnPush(warnings, 'Drum kit lookup failed: ' + (err && err.message ? err.message : String(err)));
    }
    return null;
  }

  async function _addEnginePlugin(E, trackId, plugin, warnings, label) {
    if (!plugin || !trackId || !E || !E.call) return null;
    try {
      if (plugin.pluginId) {
        return await E.call('plugin_add_by_plugin_id', { id: String(trackId), pluginId: plugin.pluginId }, { quiet: true });
      }
      if (plugin.uniqueId) {
        return await E.call('plugin_add_by_unique_id', { id: String(trackId), uniqueId: plugin.uniqueId, type: plugin.type || 'vst3' }, { quiet: true });
      }
    } catch (err) {
      const pname = plugin.name || plugin.label || plugin.pluginId || 'plugin';
      _warnPush(warnings, 'FX ' + pname + (label ? ' on ' + label : '') + ': ' + (err && err.message ? err.message : String(err)));
    }
    return null;
  }

  async function _writeEngineAutomation(E, trackId, trRole, curves, secOf, warnings, trName) {
    if (!trackId || !curves || !E || !E.call) return 0;
    let written = 0;

    // 1. Discover automatable controls on the newly created track (filter cutoff, reverb mix, gain)
    let controls = [];
    try {
      const lst = await E.call('automation_list', { track_id: String(trackId) }, { quiet: true });
      controls = (lst && (lst.controls || lst.lanes || lst.items)) || [];
    } catch (err) {
      _warnPush(warnings, 'automation_list on ' + (trName || trackId) + ': ' + (err && err.message ? err.message : String(err)));
      controls = [];
    }

    const pickControlObj = (regex) => {
      const hit = controls.find((c) => {
        const label = String((c && (c.name || c.label || c.param || c.control || c.id)) || c || '');
        return regex.test(label);
      });
      if (!hit) return null;
      if (typeof hit === 'string') return { control: hit, min: null, max: null };
      return {
        control: hit.control || hit.id || hit.key || null,
        min: typeof hit.min === 'number' ? hit.min : null,
        max: typeof hit.max === 'number' ? hit.max : null,
      };
    };

    const writeCurve = async (ctrlObj, rawPoints, transformFn) => {
      const controlName = typeof ctrlObj === 'string' ? ctrlObj : (ctrlObj && ctrlObj.control);
      if (!controlName || !Array.isArray(rawPoints) || rawPoints.length < 2) return;
      const cMin = (ctrlObj && typeof ctrlObj.min === 'number') ? ctrlObj.min : null;
      const cMax = (ctrlObj && typeof ctrlObj.max === 'number') ? ctrlObj.max : null;
      const pts = rawPoints
        .map((pt) => {
          const beat = Number(pt.beat != null ? pt.beat : pt.time || 0);
          const tSec = Math.round(Math.max(0, secOf(beat)) * 1000) / 1000;
          let val = transformFn ? transformFn(Number(pt.value || 0), cMin, cMax) : Number(pt.value || 0);
          if (cMin != null && val < cMin) val = cMin;
          if (cMax != null && val > cMax) val = cMax;
          return { time: tSec, value: Math.round(val * 10000) / 10000 };
        })
        .sort((a, b) => a.time - b.time);
      // Deduplicate identical timestamps
      const uniq = [];
      pts.forEach((p) => {
        if (!uniq.length || Math.abs(uniq[uniq.length - 1].time - p.time) > 0.002) uniq.push(p);
      });
      if (uniq.length < 2) return;
      try {
        await E.call('automation_write', {
          track_id: String(trackId),
          control: controlName,
          points: uniq,
          mode: 'replace-all',
          curve: 'linear',
          state: 'play',
        }, { quiet: true });
        written += 1;
      } catch (err) {
        _warnPush(warnings, 'automation_write (' + controlName + ') on ' + (trName || trackId) + ': ' + (err && err.message ? err.message : String(err)));
      }
    };

    // Filter cutoff sweep on Wobble Bass, Pad, or Drums (warm chill-dubstep range: 180..2400 Hz, never harsh 18kHz buzz)
    if (curves.filter_cutoff_hz && (trRole === 'wobble' || trRole === 'pad' || trRole === 'drums')) {
      const cutoffCtrl = pickControlObj(/hypnomix\s*filter.*freq|filt-?r.*cutoff|auto\s*filter.*freq/i)
        || pickControlObj(/cutoff|freq(uency)?/i);
      if (cutoffCtrl) {
        const maxHz = trRole === 'drums' ? 14000 : (trRole === 'pad' ? 2400 : 1800);
        await writeCurve(cutoffCtrl, curves.filter_cutoff_hz, (hz, cMin, cMax) => {
          const clampedHz = Math.max(120, Math.min(maxHz, hz));
          if (cMax != null && cMax <= 1.05 && (cMin == null || cMin >= 0)) {
            const norm = (Math.log(clampedHz) - Math.log(40)) / (Math.log(18000) - Math.log(40));
            return Math.max(0.08, Math.min(0.85, norm));
          }
          return clampedHz;
        });
      }
    }
    /* The swell of the risers and the pump of the pads are not written on the faders: a level line moves by S-curves of at
       most 3 dB (engineer/automation_rules.py). The blended stems have both in the sound, a pump plug-in does it live. */
    // Reverb wash mix on Pad / Risers (prefer a reverb plug-in's own mix over the synth's internal mix)
    if (curves.reverb_wash_send && (trRole === 'pad' || trRole === 'riser')) {
      const mixCtrl = pickControlObj(/starlight.*mix|supermassive.*mix|reverb.*mix/i)
        || pickControlObj(/\bmix\b|wet|dry\/wet/i);
      if (mixCtrl) {
        await writeCurve(mixCtrl, curves.reverb_wash_send, (v, cMin, cMax) => {
          const clamped = Math.max(0, Math.min(1, v));
          if (cMax != null && cMax > 2) return clamped * cMax;
          return clamped;
        });
      }
    }
    return written;
  }

  /* "Conform Tempo to Target BPM" in a song without recordings: the session takes the tempo the new parts were written for */
  async function conformSession(E, wanted, bpm) {
    if (!wanted || !(bpm > 0) || !HX.mcp || !Array.isArray(HX.mcp.tools) || !HX.mcp.tools.includes('tempo_set_points')) return;
    await E.call('tempo_set_points', { mode: 'replace-all', points: [{ bar: 1, beat: 1, bpm: Math.round(bpm * 100) / 100 }] });
  }

  /* What the panel puts into the song is one step of the undo list, however many engine steps it takes, and one that fails
     half way leaves nothing behind (js/engine_job.js). `putIn(E)` does the work through E.call, again for a redo. */
  function asOneStep(label, putIn) {
    const say = (text) => { state.notice = text; render(); };
    const run = async () => {
      const job = HX.engineJob ? await HX.engineJob.begin() : null;
      let got;
      if (!job) {                                              // an engine that can't undo
        got = await putIn(HX.mcp);
        if (typeof HX.loadFromEngine === 'function') await HX.loadFromEngine();
        return got;
      }
      try { got = await putIn(job); } catch (e) { await job.drop(); throw e; }
      await job.finish(label, {
        undone: () => say(label + ': taken out of the song again. Redo brings it back.'),
        redo: putIn,
        redone: () => say(label + ': back in the song.'),
      });
      return got;
    };
    return typeof HX.serial === 'function' ? HX.serial(run) : run();
  }

  async function setFader(E, trackId, db) {
    if (HX.mcp.tools && !HX.mcp.tools.includes('track_set_fader_db')) return;
    try { await E.call('track_set_fader_db', { id: String(trackId), db }, { quiet: true }); } catch (_) {}
  }

  /* The level line of a track that steps back while other drums play: at most 3 dB down, by S-curves that begin and end on
     the line it has (engineer/automation_rules.py). `spans` are [from, to] in seconds; two close together are one. */
  const DUCK_MAX_DB = 3;
  const DUCK_RAMP_S = 1.2;
  function duckPoints(spans, lineDb, duckDb) {
    const joined = [];
    spans.slice().sort((a, b) => a[0] - b[0]).forEach(([from, to]) => {
      const last = joined[joined.length - 1];
      if (last && from - last[1] < 2 * DUCK_RAMP_S) last[1] = Math.max(last[1], to);
      else joined.push([from, to]);
    });
    const low = lineDb + Math.max(-DUCK_MAX_DB, Math.min(0, duckDb));
    const out = [];
    const at = (time, value) => out.push({ time: Math.round(time * 1000) / 1000, value: Math.round(value * 100) / 100 });
    joined.forEach(([from, to]) => {
      const start = Math.max(0, from - DUCK_RAMP_S);
      if (to <= start + DUCK_RAMP_S) return;
      at(start, lineDb); at(start + DUCK_RAMP_S, low); at(to, low); at(to + DUCK_RAMP_S, lineDb);
    });
    return out;
  }

  function applyToStudio() {
    if (!state.allowed) return 0;
    const S = HX.S;
    if (!S || !S.session) {
      state.error = 'No active HypnoDAW session to receive tracks.';
      render();
      return 0;
    }

    // ── Transform Existing Tracks (Insert Genre-Tailored FX Chains, No New Tracks) ──
    if (state.prefs.delivery_mode === 'transform_existing_fx') {
      return (async () => {
        state.busy = true;
        state.busyLabel = 'Putting effects on your tracks…';
        state.error = '';
        state.notice = '';
        render();
        try {
          const sessionTracks = (S.session.tracks || []).map((t) => ({
            id: String(t.id),
            name: String(t.name || ''),
            kind: String(t.kind || t.type || 'audio'),
            devices: (t.devices || []).map((d) => String(d.name || d.title || '')),
          }));
          let availPlugins = [];
          if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
            try {
              const pl = await HX.mcp.call('plugin_list_available', {}, { quiet: true });
              const rawList = (pl && (pl.plugins || pl.items || pl.list)) || (Array.isArray(pl) ? pl : []);
              availPlugins = rawList.map((p) => ({
                name: String(p.name || p.label || ''),
                pluginId: String(p.pluginId || p.id || ''),
                uniqueId: String(p.uniqueId || p.unique_id || ''),
                type: String(p.type || p.format || ''),
              }));
            } catch (_e) { /* fallback */ }
          }
          const plan = await apiPost('/api/daw/remix/transform_existing_fx', {
            genre: state.prefs.genre,
            substyle: state.prefs.substyle,
            tracks: sessionTracks,
            available_plugins: availPlugins,
          });
          if (!plan || !plan.ok) {
            throw new Error((plan && plan.error) || 'The effects for this style could not be prepared.');
          }
          const list = Array.isArray(plan.tracks_transformed) ? plan.tracks_transformed : [];
          if (!list.length) {
            state.notice = 'Nothing to change for ' + (plan.genre_label || state.prefs.genre) + ': the song has no tracks yet, or they already have these effects.';
            return 0;
          }
          let insertedCount = 0;
          const summaryBits = [];
          const missing = [];
          const live = !!(HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function');
          const touched = (S.session.tracks || []).filter((t) => list.some((item) => String(item.track_id) === String(t.id)));
          let levels = null;                                     // { trackId: the value of the control that sets its level }, once measured
          const putIn = async (E) => {
            insertedCount = 0; summaryBits.length = 0; missing.length = 0;
            const before = live && !levels && HX.songParts && HX.songParts.loudness ? await HX.songParts.loudness(E, touched) : null;
            const controls = {};
            const setControl = (id, c, value) => E.call('plugin_set_parameter_by_index_value',
              { id, pluginIndex: c.pluginIndex, parameterIndex: c.parameterIndex, value }, { quiet: true });
            for (const item of list) {
              const addedOnTrack = [];
              for (const ins of (item.inserts || [])) {
                let addRes = null;
                if (live) {
                  try {
                    if (ins.pluginId) {
                      addRes = await E.call('plugin_add_by_plugin_id', { id: String(item.track_id), pluginId: ins.pluginId }, { quiet: true });
                    } else if (ins.uniqueId) {
                      addRes = await E.call('plugin_add_by_unique_id', { id: String(item.track_id), uniqueId: ins.uniqueId, type: ins.type || 'vst3' }, { quiet: true });
                    }
                  } catch (_err) { addRes = null; }
                  const pIdx = addRes && (addRes.pluginIndex ?? addRes.index ?? addRes.plugin_index);
                  if (pIdx != null && Array.isArray(ins.params) && ins.params.length) {
                    try {
                      const desc = await E.call('plugin_get_description', { id: String(item.track_id), pluginIndex: Number(pIdx) }, { quiet: true });
                      const pList = (desc && (desc.parameters || desc.params)) || [];
                      for (const want of ins.params) {
                        const needle = String(want.match || '').toLowerCase();
                        const label = (pp) => String(pp.name || pp.label || pp.id || '').toLowerCase();
                        const hit = pList.find((pp) => label(pp) === needle) || pList.find((pp) => label(pp).includes(needle));
                        if (hit && hit.index != null) {
                          const c = { pluginIndex: Number(pIdx), parameterIndex: Number(hit.index) };
                          let value = Number(want.value);
                          if (ins.level && ins.level.match === want.match) {
                            if (levels && levels[item.track_id] != null) value = levels[item.track_id];
                            controls[item.track_id] = Object.assign(c, { value, min: Number(ins.level.min), max: Number(ins.level.max) });
                          }
                          await setControl(String(item.track_id), c, value).catch(() => {});
                        }
                      }
                    } catch (_pe) { /* best-effort param tuning */ }
                  }
                  if (!addRes) { missing.push(ins.plugin_name); continue; }
                }
                insertedCount += 1;
                if (!(ins.level && ins.params.length === 1)) addedOnTrack.push(ins.plugin_name);     // one that only sets the level needs no word
              }
              if (addedOnTrack.length) {
                summaryBits.push(addedOnTrack.join(' + ') + ' on ' + item.track_name);
              }
            }
            if (live && !insertedCount) throw new Error('None of the effects could be loaded (' + missing.slice(0, 3).join(', ') + ').');
            /* how much an effect adds depends on the recording, so a few bars are played before and after, and what they
               differ by is taken back */
            if (before && Object.keys(before.loudness).length) {
              state.busyLabel = 'Setting your tracks back to the level they had…';
              render();
              const after = await HX.songParts.loudness(E, touched, before);
              if (after) {
                levels = {};
                for (const id of Object.keys(controls)) {
                  const c = controls[id], a = after.loudness[id], b = before.loudness[id];
                  if (a == null || b == null) continue;
                  levels[id] = Math.round(Math.max(c.min, Math.min(c.max, c.value + b - a)) * 10) / 10;
                  await setControl(id, c, levels[id]).catch(() => {});
                }
              }
            }
            return insertedCount;
          };
          if (live) await asOneStep('New effects on your tracks', putIn);
          else await putIn(null);
          if (typeof HX.refreshFromEngine === 'function') {
            await HX.refreshFromEngine('all').catch(() => {});
          }
          state.notice = (plan.genre_label || state.prefs.genre) + ' effects on ' + summaryBits.length + ' track'
            + (summaryBits.length === 1 ? '' : 's') + ': ' + summaryBits.slice(0, 4).join(', ')
            + (summaryBits.length > 4 ? ', …' : '') + '.'
            + (levels && list.every((item) => levels[item.track_id] != null) ? ' Every track is as loud as it was.' : '')
            + (missing.length ? ' Not loaded: ' + missing.slice(0, 3).join(', ') + '.' : '');
          return insertedCount;
        } catch (err) {
          state.error = (err && err.message) || 'Failed to transform existing tracks.';
          return 0;
        } finally {
          state.busy = false;
          state.busyLabel = '';
          render();
        }
      })();
    }

    if (!state.remix || !Array.isArray(state.remix.tracks) || !state.remix.tracks.length) {
      state.error = 'Build a remix first before applying to HypnoDAW.';
      render();
      return 0;
    }
    stopAudition(false);
    const remix = state.remix;
    const prefs = JSON.parse(JSON.stringify(state.prefs));
    const conform = conforms();
    const label = 'New parts' + (remix.genre_label || remix.genre ? ' (' + (remix.genre_label || remix.genre) + ')' : '');
    const bars = state.remix.bars
      || (state.remix.blueprint && state.remix.blueprint.bars)
      || (state.blueprint && state.blueprint.bars)
      || 32;
    const targetBpm = Number(state.remix.target_bpm || state.prefs.target_bpm || S.session.tempo || 140);
    /* where the remix lies in the session: from the song's first whole bar on, its counted beats where the players put them */
    const grid = songGrid();
    const origin = grid && !conform ? grid.origin : 0;
    const played = Array.isArray(state.remix.played_beats) && state.remix.played_beats.length > 1 ? state.remix.played_beats : null;
    const secOf = (beat) => {
      let b = Number(beat) || 0;
      if (played) {
        const i = Math.max(0, Math.min(played.length - 2, Math.floor(b)));
        b = played[i] + (b - i) * (played[i + 1] - played[i]);
      }
      return origin + (b * 60) / Math.max(40, targetBpm);
    };
    const automation = state.remix.automation || state.remix.automation_curves || {};
    const paletteReport = (state.remix && state.remix.palette_report)
      || (state.status && state.status.palette_report)
      || null;
    const selectedChain = (paletteReport && paletteReport.recommendation && paletteReport.recommendation.selected_chain) || null;

    // ── V5 Studio-Blended Audio Stems path (Pro VST3 / Fast DSP / Experimental Local AI Audio) ──
    const isStemDelivery = (
      state.prefs.delivery_mode === 'vst_stems' ||
      state.prefs.delivery_mode === 'blended_stems' ||
      state.prefs.delivery_mode === 'local_ai_audio'
    );
    const canImportBlendedStems = !!(
      isStemDelivery &&
      HX.mcp &&
      HX.mcp.connected &&
      typeof HX.mcp.call === 'function' &&
      Array.isArray(HX.mcp.tools) &&
      HX.mcp.tools.includes('session_import_audio')
    );

    if (canImportBlendedStems) {
      return (async () => {
        state.busy = true;
        state.busyLabel = state.prefs.delivery_mode === 'local_ai_audio'
          ? 'Running experimental Local AI Audio model…'
          : (state.prefs.delivery_mode === 'vst_stems'
            ? 'Rendering Pro VST3 stems with your installed synths & matching LUFS…'
            : 'Rendering studio-blended WAV stems & matching LUFS…');
        state.error = '';
        state.notice = '';
        render();
        try {
          const stillThere = HX.songParts.stillThere();
          const sources = await collectSessionAudioSources();
          const hostAudioPaths = [];
          const seenHost = new Set();
          [sources.harmonic_paths, sources.drum_paths, sources.vocal_paths].forEach((list) => {
            (Array.isArray(list) ? list : []).forEach((item) => {
              const p = typeof item === 'string' ? item : (item && item.path);
              if (p && !seenHost.has(p)) {
                seenHost.add(p);
                hostAudioPaths.push(p);
              }
            });
          });

          const renderEngine = state.prefs.delivery_mode === 'local_ai_audio'
            ? 'local_ai'
            : (state.prefs.delivery_mode === 'vst_stems' ? 'vst3' : 'dsp');

          // Compact remix payload for /api/daw/remix/render_stems (strip MPE envelopes & palette_report
          // so even 200+ bar songs stay well under the 1000 KB HTTP body limit)
          const slimRemix = {
            genre: state.remix.genre,
            substyle: state.remix.substyle,
            target_bpm: state.remix.target_bpm,
            bars: state.remix.bars,
            sections: state.remix.sections,
            automation: state.remix.automation,
            played_beats: state.remix.played_beats || undefined,
            blueprint: state.remix.blueprint ? {
              bpm: state.remix.blueprint.bpm,
              target_bpm: state.remix.blueprint.target_bpm,
              root: state.remix.blueprint.root,
              scale: state.remix.blueprint.scale,
              bars: state.remix.blueprint.bars,
            } : undefined,
            tracks: (state.remix.tracks || []).map((t) => ({
              id: t.id,
              name: t.name,
              role: t.role,
              drum_kit: t.drum_kit || undefined,
              muted_by_default: !!t.muted_by_default,
              notes: (t.notes || []).map((n) => ({
                pitch: n.pitch,
                start: n.start,
                dur: n.dur,
                vel: n.vel,
              })),
            })),
          };

          const res = await apiPost('/api/daw/remix/render_stems', {
            remix: slimRemix,
            render_engine: renderEngine,
            host_audio_paths: hostAudioPaths,
            host_mix: sources.host_mix.length ? sources.host_mix : undefined,
            session_dir: sources.session_dir || undefined,
            bpm: targetBpm,
            daw: state.activeDaw || 'ardour',
          });

          if (res && res.needs_install) {
            state.notice = res.message || 'Install a local AI audio model (ACE-Step 1.5 or MusicGen-Melody) to use Experimental Local AI Audio mode.';
            return 0;
          }

          const stems = Array.isArray(res && res.stems) ? res.stems : [];
          const stemPaths = stems.map((st) => st && st.path).filter(Boolean);
          if (!stemPaths.length) {
            throw new Error('No blended audio stems were returned by /api/daw/remix/render_stems');
          }

          stopAudition(false);
          /* level with the song's own parts or a little under them; the judge that heard them together has the last word */
          const judged = (res.release_gate && res.release_gate.fader_db) || {};
          const position = Math.round(origin * (Number(S.session.sampleRate || S.session.sr) || 48000));
          if (!stillThere()) throw new Error(HX.songParts.CHANGED);
          await asOneStep(label, async (E) => {
            const routes = async () => (((await HX.mcp.call('tracks_list', {}, { quiet: true })) || {}).tracks || []).map((tr) => ({ id: String(tr.id), name: String(tr.name || '') }));
            const has = (tool) => Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes(tool);
            const before = new Set((await routes()).map((tr) => tr.id));
            await conformSession(E, conform, targetBpm);
            await E.call('session_import_audio', { paths: stemPaths, mode: 'new_tracks', position_samples: position }, { timeoutMs: 600000 });
            const made = (await routes()).filter((tr) => !before.has(tr.id));
            if (E.tracks && !made.length) throw new Error('the engine took none of the stems');
            /* an imported track is called after its file; it gets the part's name, and one that would double a part of the song comes in muted */
            const fileOf = (st) => String(st.path).split(/[\\/]/).pop().replace(/\.[^.]+$/, '');
            for (const tr of made) {
              const st = stems.find((x) => x && x.path && fileOf(x) === tr.name);
              // straight to the master, not into a group that is there, so it passes through its effects as the song does
              if (has('route_set_output_auto')) { try { await E.call('route_set_output_auto', { route_id: tr.id }); } catch (_) {} }
              const db = [st && judged[st.role], st && st.fader_db].find((v) => typeof v === 'number' && Number.isFinite(v));
              if (db !== undefined && has('track_set_fader_db')) await E.call('track_set_fader_db', { id: tr.id, db });
              if (st && st.name && has('track_rename')) { try { await E.call('track_rename', { id: tr.id, newName: st.name }); } catch (_) {} }
              if (st) await HX.songParts.nameClips(E, tr.id, st.name);
              if (st && st.muted_by_default && has('track_set_mute')) await E.call('track_set_mute', { id: tr.id, value: true });
            }
          });
          const silent = stems.filter((st) => st && st.path && st.muted_by_default).map((st) => st.name || st.role);

          const hostLufsStr = Number.isFinite(Number(res.host_lufs))
            ? ('Host ' + Number(res.host_lufs).toFixed(1) + ' LUFS')
            : '';
          const stemSummary = stems
            .filter((st) => st && st.path)
            .map((st) => {
              const label = st.name || st.role || st.id || 'Stem';
              const lufsVal = Number(st.lufs);
              return Number.isFinite(lufsVal) ? (label + ' ' + lufsVal.toFixed(1) + ' LUFS') : label;
            })
            .join(', ');

          state.notice = 'Imported ' + stemPaths.length + ' studio-blended WAV stem'
            + (stemPaths.length === 1 ? '' : 's')
            + (hostLufsStr ? ' (' + hostLufsStr + ')' : '')
            + (stemSummary ? ': ' + stemSummary : '')
            + (silent.length ? '. Muted to begin with, unmute to hear with your song: ' + silent.join(', ') : '')
            + '. Hit Space to play with your song.';
          if (HX.toast) HX.toast(state.notice, 4200);
          return stemPaths.length;
        } catch (err) {
          state.error = 'Blended stem render/import failed: ' + (err && err.message ? err.message : String(err));
          if (HX.log && typeof HX.log === 'function') HX.log('warn', 'genSidebar · ' + state.error);
          return 0;
        } finally {
          state.busy = false;
          state.busyLabel = '';
          render();
        }
      })();
    }

    // ── Live hypnomix-engine path: create REAL MIDI tracks, load real synths/drums/FX, import MIDI & automation ──
    const hasLiveEngine = !!(
      HX.mcp &&
      HX.mcp.connected &&
      typeof HX.mcp.call === 'function' &&
      (!HX.mcp.tools || HX.mcp.tools.includes('track_add_midi'))
    );

    if (hasLiveEngine) {
      return (async () => {
        state.busy = true;
        state.busyLabel = 'Creating real MIDI tracks, synths & automation in Studio…';
        state.error = '';
        state.notice = '';
        render();
        const warnings = [];
        try {
          let createdCount = 0;
          let importedCount = 0;
          let fxCount = 0;
          let autoCount = 0;
          let carvedDrumsCount = 0;
          let msg = '';
          const song = await collectSessionAudioSources();        // what the new tracks are set level with
          let measured = null;                                    // their faders, in the order they are made: a redo does not measure again
          const putIn = async (E) => {
            const made = [];
            warnings.length = 0;
            createdCount = importedCount = fxCount = autoCount = carvedDrumsCount = 0;
            await conformSession(E, conform, targetBpm);
            const noteGrid = conform ? null : grid;
            // 1. Query available plugins from live engine
            let availPlugins = [];
            try {
              const pl = await E.call('plugin_list_available', {}, { quiet: true });
              availPlugins = (pl && (pl.plugins || pl.items || (Array.isArray(pl) ? pl : []))) || [];
            } catch (err) {
              _warnPush(warnings, 'plugin_list_available: ' + (err && err.message ? err.message : String(err)));
            }

            // Strictly split instruments vs audio FX so FX plugins (e.g. a bass splitter) are NEVER passed as track_add_midi instruments
            const availInstruments = availPlugins.filter((p) => p && p.isInstrument !== false);
            const availFx = availPlugins.filter((p) => p && p.isInstrument !== true);

            // Prefer smart palette selections from palette_report.recommendation.selected_chain
            const synthPad = _findPluginFromPalette(availInstruments, selectedChain, ['chords_pad', 'lead_arp'], [/equator\s*2/i, /strobe\s*2/i, /surge\s*xt/i, /vital/i, /ob-?xd/i, /dexed/i, /hypnomix\s*synth/i, /reasonable\s*synth/i]);
            const synthEquator = _findAvailablePlugin(availInstruments, [/equator\s*2/i]);
            const synthStrobe = _findAvailablePlugin(availInstruments, [/strobe\s*2/i]);
            const synthSub = _findPluginFromPalette(availInstruments, selectedChain, ['sub_bass'], [/strobe\s*2/i, /six\s*sines/i, /surge\s*xt/i, /vital/i, /ob-?xd/i, /dexed/i, /hypnomix\s*synth/i, /reasonable\s*synth/i]);
            const synthWobble = _findPluginFromPalette(availInstruments, selectedChain, ['mid_bass', 'sub_bass'], [/strobe\s*2/i, /surge\s*xt/i, /vital/i, /ob-?xd/i, /equator\s*2/i, /dexed/i, /hypnomix\s*synth/i, /reasonable\s*synth/i]);
            const synthDrumsFallback = _findAvailablePlugin(availInstruments, [/roli\s*studio\s*drums/i, /ace\s*fluid\s*synth/i, /bloom\s*drum/i]);
            const fxBassSplit = _findPluginFromPalette(availFx, selectedChain, ['color_fx'], [/bass\s*rift/i]);
            const fxFilter = _findPluginFromPalette(availFx, selectedChain, ['filter_fx'], [/hypnomix\s*filter/i, /hx.*auto.*filter/i, /filt-?r/i, /auto\s*filter/i, /volcano/i]);
            const fxReverb = _findPluginFromPalette(availFx, selectedChain, ['space_fx'], [/starlight/i, /valhallasupermassive/i, /hx.*reverb/i, /galactic\s*reverb/i, /neoverb/i]);
            const fxGate = _findPluginFromPalette(availFx, selectedChain, ['sidechain_fx'], [/gate-?12/i, /shaperbox/i, /lfotool/i, /kickstart/i]);

            const drumKitInfo = await _fetchDrumKit(warnings, remix.tracks.find((t) => t && t.role === 'drums'));

            for (let idx = 0; idx < remix.tracks.length; idx++) {
              const tr = remix.tracks[idx];
              const trName = tr.name || ('AI Dubstep ' + (idx + 1));
              try {
                const low = String(trName + ' ' + (tr.role || '')).toLowerCase();
                const isDrum = low.includes('drum') || tr.role === 'drums';
                const trRole = isDrum ? 'drums'
                  : low.includes('sub') ? 'sub'
                  : (low.includes('wobble') || low.includes('bass')) ? 'wobble'
                  : (low.includes('riser') || low.includes('fx')) ? 'riser'
                  : 'pad';

                if (!(tr.notes || []).length) continue;          // nothing to play: no empty track

                const isMpeTrack = !isDrum && trRole !== 'sub' && (
                  (tr.mpe && tr.mpe.enabled) ||
                  (!!prefs.mpe_enabled && (trRole === 'pad' || trRole === 'wobble' || trRole === 'riser'))
                );

                // Resolve ranked option list (up to 3 distinct installed synths/kits) when grouped_alternatives is enabled
                const rawOpts = (prefs.grouped_alternatives && Array.isArray(tr.options) && tr.options.length > 1)
                  ? tr.options
                  : null;
                const resolvedOpts = [];
                const seenInstIds = new Set();

                if (rawOpts) {
                  const maxGroupOpts = trRole === 'riser' ? 2 : 3;
                  for (let oi = 0; oi < rawOpts.length && resolvedOpts.length < maxGroupOpts; oi++) {
                    const opt = rawOpts[oi] || {};
                    const instName = String(opt.instrument || '');
                    if (isDrum && /^gen:(kit|drums):/.test(instName)) {
                      let kInfo = drumKitInfo;
                      if (!kInfo || instName !== 'gen:drums:' + tr.drum_kit) {
                        try { kInfo = await apiPost('/api/daw/sounds/kit', { id: instName }); } catch (_) {}
                      }
                      if (kInfo && kInfo.path && !seenInstIds.has(kInfo.path)) {
                        seenInstIds.add(kInfo.path);
                        const iArg = typeof kInfo.instrument === 'string'
                          ? kInfo.instrument
                          : (kInfo.instrument && (kInfo.instrument.uri || kInfo.instrument.pluginId || kInfo.instrument.name));
                        resolvedOpts.push({
                          label: opt.label || kInfo.name || instName,
                          instrumentArg: iArg,
                          sf2Path: kInfo.path,
                          muted: resolvedOpts.length > 0,
                          isMpe: false,
                        });
                      }
                    } else {
                      const hit = _findPluginByName(availInstruments, instName);
                      const key = hit && (hit.pluginId || hit.name);
                      if (hit && key && !seenInstIds.has(key)) {
                        seenInstIds.add(key);
                        resolvedOpts.push({
                          label: opt.label || hit.name,
                          instrumentArg: key,
                          sf2Path: null,
                          muted: resolvedOpts.length > 0,
                          isMpe: isMpeTrack && /equator|vital|surge|strobe/i.test(String(hit.name || '')),
                        });
                      }
                    }
                  }
                }

                // Fallback to single best instrument when no multi-option group resolved
                if (!resolvedOpts.length) {
                  let instrumentArg = undefined;
                  if (isDrum) {
                    if (drumKitInfo && drumKitInfo.instrument) {
                      instrumentArg = typeof drumKitInfo.instrument === 'string'
                        ? drumKitInfo.instrument
                        : (drumKitInfo.instrument.uri || drumKitInfo.instrument.pluginId || drumKitInfo.instrument.name);
                    } else if (synthDrumsFallback) {
                      instrumentArg = synthDrumsFallback.pluginId || synthDrumsFallback.name;
                    }
                  } else if (isMpeTrack && trRole === 'wobble' && synthStrobe) {
                    instrumentArg = synthStrobe.pluginId || synthStrobe.name;
                  } else if (trRole === 'sub' && synthSub) {
                    instrumentArg = synthSub.pluginId || synthSub.name;
                  } else if (trRole === 'wobble' && synthWobble) {
                    instrumentArg = synthWobble.pluginId || synthWobble.name;
                  } else if (synthPad) {
                    instrumentArg = synthPad.pluginId || synthPad.name;
                  } else if (isMpeTrack && synthEquator) {
                    instrumentArg = synthEquator.pluginId || synthEquator.name;
                  }
                  resolvedOpts.push({
                    label: '',
                    instrumentArg,
                    sf2Path: (isDrum && drumKitInfo && drumKitInfo.path) ? drumKitInfo.path : null,
                    muted: false,
                    isMpe: isMpeTrack,
                  });
                }

                const memberIds = [];
                for (let oi = 0; oi < resolvedOpts.length; oi++) {
                  const opt = resolvedOpts[oi];
                  const fullName = resolvedOpts.length > 1 && opt.label
                    ? (trName + ' · ' + opt.label + (oi === 0 ? ' ★' : ''))
                    : trName;

                  const addArgs = { name: fullName };
                  if (opt.instrumentArg) addArgs.instrument = String(opt.instrumentArg);
                  const res = await E.call('track_add_midi', addArgs);
                  let tid = _resolveTrackId(res);
                  if (tid == null) {
                    try {
                      const tl = await E.call('tracks_list', {}, { quiet: true });
                      const list = (tl && (tl.tracks || tl.routes || tl.items || (Array.isArray(tl) ? tl : []))) || [];
                      for (let li = list.length - 1; li >= 0; li--) {
                        if (list[li] && String(list[li].name || '') === fullName) {
                          tid = _resolveTrackId(list[li]);
                          if (tid != null) break;
                        }
                      }
                    } catch (err) {
                      _warnPush(warnings, 'tracks_list fallback for ' + fullName + ': ' + (err && err.message ? err.message : String(err)));
                    }
                  }
                  if (tid == null) {
                    _warnPush(warnings, 'Could not resolve track ID for ' + fullName);
                    continue;
                  }
                  createdCount += 1;
                  memberIds.push(String(tid));

                  // Load drum kit SF2 onto the drum track's soundfont player
                  if (opt.sf2Path) {
                    const pid = _resolveProcessorId(res);
                    if (pid != null) {
                      try {
                        await E.call('sf2_load', { track_id: String(tid), processor_id: String(pid), path: opt.sf2Path }, { quiet: true });
                      } catch (err) {
                        _warnPush(warnings, 'sf2_load on ' + fullName + ': ' + (err && err.message ? err.message : String(err)));
                      }
                    } else {
                      _warnPush(warnings, 'Drum track ' + fullName + ' missing processor_id for sf2_load');
                    }
                  }

                  if (opt.instrumentArg && HX.synthSound && HX.synthSound.is(String(opt.instrumentArg))) {
                    try { await HX.synthSound(E, tid, 0, trRole, targetBpm); } catch (_) { /* it plays its start sound */ }
                  }

                  // Enable MPE (Lower Zone, 15 member channels, 48-semitone bend) on tracks whose synth plays MPE
                  if (opt.isMpe && (!HX.mcp.tools || HX.mcp.tools.includes('track_set_mpe'))) {
                    const mpeCfg = (tr.mpe && typeof tr.mpe === 'object') ? tr.mpe : {};
                    try {
                      await E.call('track_set_mpe', {
                        track_id: String(tid),
                        zone: mpeCfg.zone || 'lower',
                        members: Number(mpeCfg.members || 15),
                        member_bend_range: Number(mpeCfg.member_bend_range || 48),
                        global_bend_range: Number(mpeCfg.global_bend_range || 2),
                      }, { quiet: true });
                    } catch (err) {
                      _warnPush(warnings, 'track_set_mpe on ' + fullName + ': ' + (err && err.message ? err.message : String(err)));
                    }
                  }

                  // Import all generated MIDI notes as a real region on the track (matching pianoroll.js payload)
                  const midiCh = isDrum ? 10 : 1;
                  const midi = _notesForEngine(tr.notes, midiCh, isDrum, noteGrid);
                  if (midi.midi_events.length) {
                    const startBar = noteGrid ? noteGrid.bar : 1;
                    const lastOn = (tr.notes || []).reduce((m, n) => Math.max(m, Number(n.start != null ? n.start : n.t) || 0), 0);
                    const lastBar = noteGrid ? noteGrid.place(lastOn).bar : 1 + Math.floor(lastOn / 4);
                    const endBar = Math.max(startBar + bars, lastBar + 1);
                    try {
                      await E.call('midi_note_import_json_to_new_region_bbt', {
                        trackId: String(tid),
                        name: fullName + ' · ' + prefs.substyle,
                        startBar,
                        startBeat: 1,
                        endBar,
                        endBeat: 1,
                        midi,
                      });
                      importedCount += 1;
                    } catch (err) {
                      _warnPush(warnings, 'MIDI import on ' + fullName + ': ' + (err && err.message ? err.message : String(err)));
                    }
                  }

                  // Add real FX plugins (Bass splitter, Filter sweeps, Atmospheric Reverb, Sidechain Gate)
                  if (trRole === 'wobble' && fxBassSplit) {
                    if (await _addEnginePlugin(E, tid, fxBassSplit, warnings, fullName)) fxCount += 1;
                  }
                  if (fxFilter && (trRole === 'wobble' || trRole === 'pad' || trRole === 'drums')) {
                    if (await _addEnginePlugin(E, tid, fxFilter, warnings, fullName)) fxCount += 1;
                  }
                  if (fxReverb && (trRole === 'pad' || trRole === 'riser' || (trRole === 'wobble' && prefs.substyle === 'melodic_chill'))) {
                    if (await _addEnginePlugin(E, tid, fxReverb, warnings, fullName)) fxCount += 1;
                  }
                  if (fxGate && Number(prefs.sidechain_pump || 0) >= 25 && (trRole === 'pad' || trRole === 'wobble')) {
                    const gAdded = await _addEnginePlugin(E, tid, fxGate, warnings, fullName);
                    if (gAdded) {
                      fxCount += 1;
                      const gIdx = gAdded.pluginIndex != null ? gAdded.pluginIndex : gAdded.index;
                      if (gIdx != null) {
                        try {
                          await E.call('plugin_set_parameter_by_index_value', { id: String(tid), pluginIndex: Number(gIdx), parameterIndex: 0, value: 0.35 }, { quiet: true });
                        } catch (_) {}
                      }
                    }
                  }

                  // A start that is never loud; once all of them are there each is measured and set beside the song (below)
                  const roleFaderDb = trRole === 'drums' ? (opt.sf2Path ? -2 : -8) : (trRole === 'sub' ? -10 : (trRole === 'wobble' ? -16 : -14));
                  await setFader(E, tid, roleFaderDb);
                  if (midi.midi_events.length) made.push({ id: String(tid), role: trRole, muted: !!(opt.muted || tr.muted_by_default), notes: tr.notes });

                  // Write real automation curves (filter sweeps, risers, sidechain ducking, reverb wash)
                  autoCount += await _writeEngineAutomation(E, tid, trRole, tr.automation || automation, secOf, warnings, fullName);

                  // Mute alternative options (optIdx > 0) AND tracks muted_by_default (e.g. drums when preserving host drums)
                  if ((opt.muted || tr.muted_by_default) && (!HX.mcp.tools || HX.mcp.tools.includes('track_set_mute'))) {
                    try {
                      await E.call('track_set_mute', { id: String(tid), value: true }, { quiet: true });
                    } catch (err) {
                      _warnPush(warnings, 'track_set_mute on ' + fullName + ': ' + (err && err.message ? err.message : String(err)));
                    }
                  }
                }

                // Wrap multi-option tracks into a foldable Group Track folder
                if (memberIds.length > 1 && (!HX.mcp.tools || HX.mcp.tools.includes('group_create'))) {
                  try {
                    const gName = tr.group_name || ('AI · ' + trName);
                    for (let n = 1; ; n++) {                  // a second set of the same style is a group of its own
                      try {
                        await E.call('group_create', { name: n > 1 ? gName + ' ' + n : gName, track_ids: memberIds }, { quiet: true });
                        break;
                      } catch (err) {
                        if (n >= 20 || !/exists already/.test(String(err && err.message))) throw err;
                      }
                    }
                  } catch (err) {
                    _warnPush(warnings, 'group_create for ' + trName + ': ' + (err && err.message ? err.message : String(err)));
                  }
                }
              } catch (trErr) {
                _warnPush(warnings, trName + ' failed: ' + (trErr && trErr.message ? trErr.message : String(trErr)));
              }
            }

            if (!createdCount) throw new Error(warnings[0] || 'the engine made no track');

            if (!measured) {
              state.busyLabel = 'Setting the new tracks level with your song…';
              render();
              const got = await HX.songParts.levels(E, made, { secOf, bars, origin: grid ? grid.origin : 0, host_mix: song.host_mix,
                balance: prefs.companion_balance || remix.companion_balance, taste: remix.taste });
              measured = made.map((m) => (got[m.id] ? got[m.id].fader_db : null));
            }
            for (let i = 0; i < made.length; i++) if (measured[i] != null) await setFader(E, made[i].id, measured[i]);

            // New Beat: the drums that are in the song step back a little while the new ones play
            const alignPlan = remix.user_drum_align_plan;
            if (prefs.drum_groove_mode === 'ai_sets_groove' && alignPlan) {
              const drops = (remix.sections || (remix.blueprint && remix.blueprint.sections) || [])
                .filter((x) => String((x && (x.kind || x.role || x.type || x.name || x.label)) || '').toLowerCase().includes('drop'))
                .map((x) => {
                  const at = HX.songParts.section(x);
                  return [secOf(at.from), secOf(at.to)];
                });
              const duckDb = Number.isFinite(Number(alignPlan.duck_db_during_drop)) ? Number(alignPlan.duck_db_during_drop) : -DUCK_MAX_DB;
              const userDrums = (S.session.tracks || []).filter((tr) => tr && tr.id != null && !isGeneratedRemixTrack(tr)
                && HX.songParts.kindOf(tr) === 'audio' && classifyAudioTrack(tr) === 'drum');
              for (const uTr of drops.length ? userDrums : []) {
                const line = Number(uTr.faderDb) || 0;
                if (line < -60) continue;                                  // it is not heard
                try {
                  const lane = await E.call('automation_get', { track_id: String(uTr.id), control: 'gain' }, { quiet: true });
                  if (lane && ((lane.pointList || []).length || Number(lane.points) > 0)) continue;   // it has level moves of its own: those stay
                  const points = duckPoints(drops, line, duckDb);
                  if (!points.length) continue;
                  await E.call('automation_write', {
                    track_id: String(uTr.id), control: 'gain', points, mode: 'replace-all', curve: 's_curve', state: 'play',
                  }, { quiet: true });
                  carvedDrumsCount += 1;
                } catch (err) {
                  _warnPush(warnings, 'Lowering ' + (uTr.name || uTr.id) + ' in the drops: ' + (err && err.message ? err.message : String(err)));
                }
              }
            }
            return createdCount;
          };
          await asOneStep(label, putIn);
          msg = 'Added ' + createdCount + ' live MIDI track' + (createdCount === 1 ? '' : 's')
            + ' (' + importedCount + ' MIDI clip' + (importedCount === 1 ? '' : 's')
            + ', ' + fxCount + ' FX plugins, ' + autoCount + ' automation lane' + (autoCount === 1 ? '' : 's')
            + (carvedDrumsCount ? ', ' + carvedDrumsCount + ' of your drum tracks step' + (carvedDrumsCount === 1 ? 's' : '') + ' back in the drops' : '')
            + ') to your session! Hit Space to play with your song.';
          if (warnings.length) {
            const shown = warnings.slice(0, 3).join('; ');
            const more = warnings.length > 3 ? ' (+' + (warnings.length - 3) + ' more)' : '';
            msg += ' Warnings: ' + shown + more;
          }
          state.notice = msg;
          if (HX.toast) HX.toast(state.notice, warnings.length ? 5200 : 3600);
          return createdCount;
        } catch (err) {
          state.error = 'Engine apply failed: ' + (err && err.message ? err.message : String(err));
          if (HX.log && typeof HX.log === 'function') HX.log('warn', 'genSidebar · ' + state.error);
          return 0;
        } finally {
          state.busy = false;
          state.busyLabel = '';
          render();
        }
      })();
    }

    // ── Offline / Mock fallback (when engine is not connected) ──
    const tracks = S.session.tracks || (S.session.tracks = []);
    const startBeat = 0;
    const clipLen = bars * 4;
    const prevTempo = S.session.tempo;
    const addedTracks = [];

    state.remix.tracks.forEach((tr, idx) => {
      const tid = 'gen_remix_' + Date.now() + '_' + idx;
      const cid = 'gen_clip_' + Date.now() + '_' + idx;
      const notes = (tr.notes || []).map((n, ni) => ({
        id: cid + '_n' + ni,
        pitch: n.pitch,
        start: n.start,
        dur: n.dur,
        vel: n.vel,
      }));
      const clip = {
        id: cid,
        name: (tr.name || 'Remix Track') + ' · ' + state.prefs.substyle,
        start: startBeat,
        len: clipLen,
        gainDb: 0,
        color: tr.color || '#8b7ae6',
        notes,
        generated: {
          genre: state.prefs.genre,
          substyle: state.prefs.substyle,
          bpm: targetBpm,
          engine_mode: state.prefs.engine_mode,
        },
      };
      const devices = (tr.devices || tr.recommended_devices || []).map((d, di) => ({
        id: tid + '_dev_' + di,
        name: typeof d === 'string' ? d : (d.name || 'Synth'),
        type: (typeof d === 'object' && d.type) || 'instrument',
        bypass: false,
      }));
      addedTracks.push({
        id: tid,
        name: tr.name || ('Remix ' + (idx + 1)),
        type: 'midi',
        color: tr.color || '#8b7ae6',
        faderDb: -5.0,
        pan: 0,
        mute: false,
        solo: false,
        arm: false,
        height: 60,
        meter: { l: -60, r: -60, pk: -60, clip: false },
        sends: (S.session.returns || []).map((r, ri) => ({ index: ri, name: r.name, db: ri === 0 ? -16 : -22 })),
        devices,
        clips: [clip],
        automation: tr.automation || automation,
        slots: [],
      });
    });

    const doApply = () => {
      addedTracks.forEach((t) => tracks.push(t));
      if (conforms() && Number.isFinite(targetBpm) && targetBpm > 0) {
        S.session.tempo = targetBpm;
        const tEl = $('#tempo');
        if (tEl) tEl.textContent = targetBpm.toFixed(2);
      }
      if (!S.session.lengthBeats || S.session.lengthBeats < startBeat + clipLen + 16) {
        S.session.lengthBeats = startBeat + clipLen + 16;
      }
      if (HX.select && addedTracks[0]) HX.select(addedTracks[0].id);
      if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
      if (HX.mountMixer) HX.mountMixer();
      if (HX.mountSession) HX.mountSession();
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) {
        HX.emit('session-light');
        HX.emit('select');
      }
    };

    const doUndo = () => {
      addedTracks.forEach((t) => {
        const i = tracks.indexOf(t);
        if (i >= 0) tracks.splice(i, 1);
      });
      if (Number.isFinite(prevTempo)) {
        S.session.tempo = prevTempo;
        const tEl = $('#tempo');
        if (tEl) tEl.textContent = prevTempo.toFixed(2);
      }
      if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
      if (HX.mountMixer) HX.mountMixer();
      if (HX.mountSession) HX.mountSession();
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) HX.emit('session-light');
    };

    doApply();
    if (S.history) {
      S.history.push({
        label: 'Remix: ' + state.prefs.substyle + ' (' + addedTracks.length + ' tracks)',
        undo: doUndo,
        redo: doApply,
      });
      S.future = [];
      if (HX.syncUndoRedo) HX.syncUndoRedo();
      if (HX.emit) HX.emit('history');
    }

    state.error = '';
    state.notice = 'Applied ' + addedTracks.length + ' editable MIDI track'
      + (addedTracks.length === 1 ? '' : 's') + ' to HypnoDAW (⌘Z to undo).';
    if (HX.toast) HX.toast(state.notice, 2600);
    render();
    return addedTracks.length;
  }

  async function exportAls() {
    if (!state.allowed || state.busy) return null;
    state.busy = true;
    state.busyLabel = 'Exporting Ableton Live .als…';
    state.error = '';
    render();
    try {
      const payload = buildPayload();
      payload.daw_target = 'live';
      if (state.remix) payload.remix = state.remix;
      const res = await apiPost('/api/daw/remix/export_als', payload);
      state.exportResult = res;
      state.notice = 'Exported Ableton Live project (.als).';
      if (HX.toast) HX.toast('Saved Ableton .als: ' + (res.path || 'done'), 3000);
      return res;
    } catch (err) {
      state.error = err && err.message ? err.message : 'Ableton .als export failed';
      return null;
    } finally {
      state.busy = false;
      state.busyLabel = '';
      render();
    }
  }

  const ROLE_LABELS = {
    sub_bass: 'Sub Bass',
    mid_bass: 'Mid / Wobble Bass',
    chords_pad: 'Chords / Pad',
    lead_arp: 'Lead / Arp',
    drums: 'Drums',
    filter_fx: 'Filter FX',
    space_fx: 'Space / Reverb',
    sidechain_fx: 'Sidechain Pump',
    color_fx: 'Bass Split / Color',
  };

  function humanizeRole(role) {
    if (!role) return 'General';
    const key = String(role).toLowerCase();
    if (ROLE_LABELS[key]) return ROLE_LABELS[key];
    return key.replace(/[_-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function getPaletteReport() {
    if (state.remix && state.remix.palette_report) return state.remix.palette_report;
    if (state.status && state.status.palette_report) return state.status.palette_report;
    return null;
  }

  function getCurrentGenreLabel() {
    const genres = normalizeGenres();
    const cur = genres.find((g) => g.id === state.prefs.genre);
    return (cur && cur.label) || state.prefs.genre || 'Dubstep / EDM';
  }

  function renderTierBadge(tier) {
    const t = String(tier || 'stock').toLowerCase();
    if (t === 'licensed' || t === 'commercial' || t === 'pro') {
      return h('span.gs-badge.licensed', { 'data-tier': 'licensed' }, 'Licensed VST');
    }
    if (t === 'free' || t === 'oss' || t === 'open_source') {
      return h('span.gs-badge.free', { 'data-tier': 'free' }, 'Free / OSS');
    }
    return h('span.gs-badge.stock', { 'data-tier': 'stock' }, 'Stock');
  }

  function isSafeExternalUrl(url) {
    return typeof url === 'string' && /^https?:\/\//i.test(url.trim());
  }

  function formatChordProgression(bp) {
    if (!bp || typeof bp !== 'object') return '';
    let rawLabels = [];
    if (Array.isArray(bp.bar_chords) && bp.bar_chords.length) {
      rawLabels = bp.bar_chords.map((bc) => {
        if (typeof bc === 'string') return bc.trim();
        if (!bc || typeof bc !== 'object') return '';
        if (String(bc.quality || '').toLowerCase() === 'rest') return '—';
        return String(bc.label || '').trim();
      }).filter(Boolean);
    } else if (Array.isArray(bp.chords) && bp.chords.length) {
      rawLabels = bp.chords.map((c) => String(c || '').trim()).filter(Boolean);
    }
    if (!rawLabels.length) return '';

    // Collapse consecutive identical chords into a compact progression preview
    const nonRest = rawLabels.some((lbl) => lbl !== '—' && lbl.toLowerCase() !== 'rest');
    const compact = [];
    rawLabels.forEach((lbl) => {
      const clean = (lbl.toLowerCase() === 'rest') ? '—' : lbl;
      if (nonRest && !compact.length && clean === '—') return;
      if (!compact.length || compact[compact.length - 1] !== clean) {
        compact.push(clean);
      }
    });
    if (!compact.length) return '';
    const maxShown = 12;
    const shown = compact.slice(0, maxShown).join(' → ');
    return compact.length > maxShown ? (shown + ' …') : shown;
  }

  function formatDrumGrooveSummary(bp) {
    const dg = bp && bp.drum_groove;
    if (!dg || !dg.has_user_drums) return '';
    let kicks = Number.isFinite(Number(dg.total_kicks)) ? Number(dg.total_kicks) : 0;
    let snares = Number.isFinite(Number(dg.total_snares)) ? Number(dg.total_snares) : 0;
    if (!kicks && !snares && Array.isArray(dg.bars)) {
      dg.bars.forEach((b) => {
        if (b && Array.isArray(b.kicks)) kicks += b.kicks.length;
        if (b && Array.isArray(b.snares)) snares += b.snares.length;
      });
    }
    return 'User drums: ' + kicks + ' kick' + (kicks === 1 ? '' : 's') + ', '
      + snares + ' snare' + (snares === 1 ? '' : 's') + ' detected';
  }

  function loadCustomPresets() {
    try {
      if (typeof window !== 'undefined' && window.localStorage) {
        const raw = window.localStorage.getItem(CUSTOM_PRESETS_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (Array.isArray(parsed)) return parsed.filter((p) => p && p.id && p.name && p.prefs);
        }
      }
    } catch (_) {}
    if (HX.prefs && typeof HX.prefs.get === 'function') {
      const saved = HX.prefs.get(CUSTOM_PRESETS_KEY, null);
      if (Array.isArray(saved)) return saved.filter((p) => p && p.id && p.name && p.prefs);
    }
    return [];
  }

  function persistCustomPresets() {
    try {
      if (typeof window !== 'undefined' && window.localStorage) {
        window.localStorage.setItem(CUSTOM_PRESETS_KEY, JSON.stringify(state.customPresets));
      }
    } catch (_) {}
    if (HX.prefs && typeof HX.prefs.set === 'function') {
      HX.prefs.set(CUSTOM_PRESETS_KEY, state.customPresets);
    }
  }

  function getAllPresets() {
    return BUILTIN_PRESETS.concat(state.customPresets || []);
  }

  function applyPreset(presetId) {
    const preset = getAllPresets().find((p) => p.id === presetId);
    if (!preset) return false;
    state.activePresetId = preset.id;
    const p = preset.prefs || {};
    Object.keys(p).forEach((k) => {
      if (k === 'keep_stems' && p.keep_stems && typeof p.keep_stems === 'object') {
        state.prefs.keep_stems = Object.assign({}, state.prefs.keep_stems, p.keep_stems);
      } else if (p[k] !== undefined) {
        state.prefs[k] = p[k];
      }
    });
    state.remix = null;
    state.notice = 'Loaded preset “' + preset.name + '” — click ' + (state.prefs.delivery_mode === 'transform_existing_fx' ? 'One-Click Transform FX' : 'One-Click Auto-Remix') + ' to apply.';
    render();
    return true;
  }

  function saveCustomPreset(name) {
    const clean = String(name || '').trim();
    if (!clean) return null;
    const id = 'custom_' + Date.now();
    const snapshot = Object.assign({}, state.prefs, {
      keep_stems: Object.assign({}, state.prefs.keep_stems),
    });
    const entry = {
      id,
      name: clean,
      desc: 'Custom preset · ' + getCurrentGenreLabel(),
      custom: true,
      prefs: snapshot,
    };
    state.customPresets = (state.customPresets || []).filter((p) => p.name.toLowerCase() !== clean.toLowerCase());
    state.customPresets.push(entry);
    persistCustomPresets();
    state.activePresetId = entry.id;
    state.savingPreset = false;
    state.presetDraftName = '';
    state.notice = 'Saved custom preset “' + clean + '”.';
    render();
    return entry;
  }

  function deleteCustomPreset(presetId) {
    const before = (state.customPresets || []).length;
    state.customPresets = (state.customPresets || []).filter((p) => p.id !== presetId);
    if (state.customPresets.length === before) return false;
    persistCustomPresets();
    if (state.activePresetId === presetId) state.activePresetId = BUILTIN_PRESETS[0].id;
    render();
    return true;
  }

  async function oneClickAutoRemix() {
    if (!state.allowed || state.busy) return null;
    state.error = '';
    if (state.prefs.delivery_mode === 'transform_existing_fx') {
      return applyToStudio();
    }
    if (!state.blueprint) {
      const bp = await analyzeSong();
      if (!bp && state.error) return null;
    }
    const built = await buildRemix();
    if (!built) return null;
    return applyToStudio();
  }

  /* ── Render Views ── */
  function renderTransformTab() {
    const genres = normalizeGenres();
    const substyles = normalizeSubstyles();
    const activeSub = substyles.find((s) => s.id === state.prefs.substyle) || substyles[0];
    const allPresets = getAllPresets();
    const activePreset = allPresets.find((p) => p.id === state.activePresetId) || null;
    const frag = h('div.gs-tab-body');

    // 1. Genre selector (used in Quick Setup)
    const genreSel = h('select.gs-select', {
      id: 'gsGenre',
      'aria-label': 'Target Genre',
      onchange: (e) => {
        state.prefs.genre = e.target.value;
        const nextSubs = normalizeSubstyles();
        if (nextSubs.length) {
          state.prefs.substyle = nextSubs[0].id;
          if (state.prefs.conform_tempo && nextSubs[0].bpm) {
            state.prefs.target_bpm = nextSubs[0].bpm;
          }
        }
        state.remix = null;
        render();
        // Refresh genre-specific free/OSS instrument, drum-kit & FX recommendations live
        apiGet('/api/daw/remix/status?genre=' + encodeURIComponent(state.prefs.genre)).then((st) => {
          if (st && st.ok && st.palette_report) {
            state.status = Object.assign({}, state.status || {}, { palette_report: st.palette_report });
            render();
          }
        }).catch(() => {});
      },
    }, genres.map((g) => h('option', {
      value: g.id,
      disabled: !g.enabled,
      selected: g.id === state.prefs.genre,
    }, g.enabled ? g.label : (g.label + ' — Coming soon'))));

    const subSel = h('select.gs-select', {
      id: 'gsSubstyle',
      'aria-label': 'Sub-Style',
      onchange: (e) => {
        state.prefs.substyle = e.target.value;
        const found = substyles.find((s) => s.id === state.prefs.substyle);
        if (state.prefs.conform_tempo && found && found.bpm) state.prefs.target_bpm = found.bpm;
        state.remix = null;
        render();
        // Refresh genre-specific free/OSS instrument, drum-kit & FX recommendations live
        apiGet('/api/daw/remix/status?genre=' + encodeURIComponent(state.prefs.genre)).then((st) => {
          if (st && st.ok && st.palette_report) {
            state.status = Object.assign({}, state.status || {}, { palette_report: st.palette_report });
            render();
          }
        }).catch(() => {});
      },
    }, substyles.map((s) => h('option', {
      value: s.id,
      selected: s.id === state.prefs.substyle,
    }, s.label)));

    const engineSeg = h('div.gs-seg.gs-seg-3', { role: 'radiogroup', 'aria-label': 'Engine Mode' },
      ENGINE_MODES.map((m) => h('button.gs-seg-btn' + (state.prefs.engine_mode === m.id ? '.on' : ''), {
        type: 'button',
        'data-engine-mode': m.id,
        'aria-pressed': state.prefs.engine_mode === m.id ? 'true' : 'false',
        onclick: () => { state.prefs.engine_mode = m.id; state.activePresetId = ''; render(); },
      }, m.label)));

    // ── Quick 2-Click Setup Card (Presets + 2 Essential Toggles + One-Click Auto-Remix) ──
    const presetPills = h('div.gs-preset-grid', { id: 'gsPresetGrid', role: 'group', 'aria-label': 'Quick Presets' },
      allPresets.map((pr) => h('button.gs-preset-pill' + (state.activePresetId === pr.id ? '.on' : ''), {
        type: 'button',
        'data-preset-id': pr.id,
        'aria-pressed': state.activePresetId === pr.id ? 'true' : 'false',
        onclick: () => applyPreset(pr.id),
      },
        h('span', null, pr.name),
        pr.custom ? h('span.gs-preset-del', {
          role: 'button',
          title: 'Delete preset',
          onclick: (ev) => { ev.stopPropagation(); deleteCustomPreset(pr.id); },
        }, '×') : null)),
      h('button.gs-preset-pill', {
        id: 'gsBtnSavePreset',
        type: 'button',
        onclick: () => { state.savingPreset = !state.savingPreset; render(); },
      }, state.savingPreset ? 'Cancel' : '+ Save Preset'));

    const savePresetRow = state.savingPreset ? h('div.gs-preset-save-row', { id: 'gsSavePresetRow' },
      h('input.gs-input', {
        id: 'gsPresetNameInput',
        type: 'text',
        placeholder: 'Preset name (e.g. My Rock Groove)',
        value: state.presetDraftName || '',
        oninput: (e) => { state.presetDraftName = e.target.value; },
        onkeydown: (e) => { if (e.key === 'Enter') saveCustomPreset(state.presetDraftName); },
      }),
      h('button.gs-btn.primary', {
        id: 'gsBtnConfirmSavePreset',
        type: 'button',
        onclick: () => saveCustomPreset(state.presetDraftName),
      }, 'Save')) : null;

    const quickTimingSeg = h('div.gs-seg.gs-seg-2', {
      id: 'gsQuickTiming',
      role: 'radiogroup',
      'aria-label': 'Timing Feel',
    }, QUICK_TIMING_MODES.map((m) => h('button.gs-seg-btn' + (state.prefs.drum_groove_mode === m.id ? '.on' : ''), {
      type: 'button',
      'data-quick-timing': m.id,
      'aria-pressed': state.prefs.drum_groove_mode === m.id ? 'true' : 'false',
      onclick: () => { state.prefs.drum_groove_mode = m.id; state.activePresetId = ''; render(); },
    }, m.label)));

    const quickSourceSeg = h('div.gs-seg.gs-seg-3', {
      id: 'gsQuickSource',
      role: 'radiogroup',
      'aria-label': 'Sound Source',
    }, QUICK_SOURCE_MODES.map((m) => h('button.gs-seg-btn' + (state.prefs.delivery_mode === m.id ? '.on' : ''), {
      type: 'button',
      'data-quick-source': m.id,
      'aria-pressed': state.prefs.delivery_mode === m.id ? 'true' : 'false',
      onclick: () => { state.prefs.delivery_mode = m.id; state.activePresetId = ''; render(); },
    }, m.label)));

    const oneClickLabel = state.busy && state.busyLabel
      ? state.busyLabel
      : (state.prefs.delivery_mode === 'transform_existing_fx'
        ? '✦ One-Click Transform FX'
        : '✦ One-Click Auto-Remix');

    frag.append(h('div.gs-card.gs-quick-card', { id: 'gsQuickCard' },
      h('div.gs-card-h', null,
        h('span', null, 'Quick Remix (2 Clicks)'),
        h('span.gs-val', null, getCurrentGenreLabel())),
      h('div.gs-field', null,
        h('label.gs-label', { for: 'gsGenre' }, '1. Genre'),
        genreSel),
      h('div.gs-field', null,
        h('span.gs-label', null, '2. Preset'),
        presetPills,
        savePresetRow,
        activePreset && activePreset.desc ? h('div.gs-hint', { id: 'gsPresetDesc' }, activePreset.desc) : null),
      h('div.gs-field', null,
        h('span.gs-label', null, 'Timing'),
        quickTimingSeg),
      h('div.gs-field', null,
        h('span.gs-label', null, 'Sound Source'),
        quickSourceSeg),
      h('div.gs-actions-full', null,
        h('button.gs-btn.gs-btn-oneclick', {
          id: 'gsBtnOneClick',
          type: 'button',
          disabled: state.busy,
          onclick: () => oneClickAutoRemix(),
        }, oneClickLabel))));

    // Compact Smart Plugin Advisor tip right under Quick Card so missing free/OSS plugins are visible immediately
    const palReport = getPaletteReport();
    const palRec = palReport && palReport.recommendation;
    if (palRec) {
      const upgrades = Array.isArray(palRec.licensed_upgrades) ? palRec.licensed_upgrades : [];
      const missingFree = Array.isArray(palRec.missing_free_recommendations) ? palRec.missing_free_recommendations : [];
      const tipParts = [];
      if (upgrades.length) {
        tipParts.push('Using ' + upgrades.slice(0, 2).map((u) => u.plugin).join(' + ') + ' (Licensed VST)');
      } else if (palRec.summary) {
        tipParts.push(palRec.summary);
      }
      if (missingFree.length) {
        const names = missingFree.slice(0, 3).map((m) => m.name || m.id).join(', ');
        const more = missingFree.length > 3 ? (' +' + (missingFree.length - 3) + ' more') : '';
        const gLabel = getCurrentGenreLabel();
        tipParts.push('Install free/OSS tools for ' + gLabel + ': ' + names + more);
      }
      if (tipParts.length) {
        frag.append(h('div.gs-tip-bar', { id: 'gsAdvisorTip' },
          h('div.gs-tip-text', null, tipParts.join(' · ')),
          h('button.gs-link-btn', {
            id: 'gsBtnViewEnginesTip',
            type: 'button',
            onclick: () => setTab('engines'),
          }, missingFree.length ? 'Install Free Tools →' : 'Engines →')));
      }
    }

    // Build Advanced Settings container (keeps ALL existing options & DOM IDs intact)
    const advBody = h('div.gs-adv-body');

    advBody.append(h('div.gs-card', null,
      h('div.gs-card-h', null, h('span', null, 'Style & Engine')),
      h('div.gs-field', null,
        h('label.gs-label', { for: 'gsSubstyle' }, 'Sub-Style'),
        subSel,
        activeSub && activeSub.desc ? h('div.gs-hint', null, activeSub.desc) : null),
      h('div.gs-field', null,
        h('span.gs-label', null, 'Engine Mode'),
        engineSeg)));

    // 2. Original Instrumentation card
    const stemDefs = [
      { key: 'vocals', label: 'Vocals' },
      { key: 'other', label: 'Melody / Other' },
      { key: 'bass', label: 'Original Bass' },
      { key: 'drums', label: 'Original Drums' },
    ];
    advBody.append(h('div.gs-card', null,
      h('div.gs-card-h', null,
        h('span', null, 'Original Instrumentation'),
        h('span.gs-val', { id: 'gsPreserveVal' }, state.prefs.preserve_amount + '%')),
      h('div.gs-field', null,
        h('label.gs-label', { for: 'gsPreserve' }, 'Preserve Original'),
        h('input.gs-range', {
          id: 'gsPreserve',
          type: 'range',
          min: '0',
          max: '100',
          step: '5',
          value: String(state.prefs.preserve_amount),
          oninput: (e) => {
            state.prefs.preserve_amount = Number(e.target.value);
            const v = $('#gsPreserveVal');
            if (v) v.textContent = state.prefs.preserve_amount + '%';
          },
        })),
      h('div.gs-stems', { role: 'group', 'aria-label': 'Keep Original Stems' },
        stemDefs.map((st) => {
          const on = !!state.prefs.keep_stems[st.key];
          return h('button.gs-stem-btn' + (on ? '.on' : ''), {
            type: 'button',
            'data-stem': st.key,
            'aria-pressed': on ? 'true' : 'false',
            onclick: () => {
              state.prefs.keep_stems[st.key] = !state.prefs.keep_stems[st.key];
              render();
            },
          }, h('span', null, st.label), h('i.gs-stem-dot', { 'aria-hidden': 'true' }));
        }))));

    // 3. Feel & Transitions card
    const wobbleSeg = h('div.gs-seg.gs-seg-4', { role: 'radiogroup', 'aria-label': 'Wobble LFO Rate' },
      WOBBLE_RATES.map((rate) => h('button.gs-seg-btn' + (state.prefs.wobble_rate === rate ? '.on' : ''), {
        type: 'button',
        'data-wobble-rate': rate,
        'aria-pressed': state.prefs.wobble_rate === rate ? 'true' : 'false',
        onclick: () => { state.prefs.wobble_rate = rate; render(); },
      }, rate)));

    const activeGrooveMode = DRUM_GROOVE_MODES.find((m) => m.id === state.prefs.drum_groove_mode) || DRUM_GROOVE_MODES[0];
    const drumGrooveSeg = h('div.gs-seg.gs-seg-2', {
      id: 'gsDrumGrooveMode',
      role: 'radiogroup',
      'aria-label': 'Drum Groove Sync',
    }, DRUM_GROOVE_MODES.map((m) => h('button.gs-seg-btn' + (activeGrooveMode.id === m.id ? '.on' : ''), {
      type: 'button',
      'data-drum-groove-mode': m.id,
      'aria-pressed': activeGrooveMode.id === m.id ? 'true' : 'false',
      onclick: () => { state.prefs.drum_groove_mode = m.id; render(); },
    }, m.label)));

    advBody.append(h('div.gs-card', null,
      h('div.gs-card-h', null, h('span', null, 'Feel & Transitions')),
      h('div.gs-field', null,
        h('span.gs-label', null, 'Drum Groove Sync'),
        drumGrooveSeg,
        h('div.gs-hint', { id: 'gsDrumGrooveHint' }, activeGrooveMode.desc)),
      h('div.gs-field-row', null,
        h('label.gs-label', { for: 'gsTargetBpm' }, 'Target BPM'),
        h('input.gs-input.gs-input-bpm', {
          id: 'gsTargetBpm',
          type: 'number',
          min: '60',
          max: '200',
          step: '1',
          value: String(state.prefs.target_bpm),
          onchange: (e) => {
            const v = Math.max(60, Math.min(200, Number(e.target.value) || 140));
            state.prefs.target_bpm = v;
            e.target.value = String(v);
          },
        })),
      h('label.gs-check', null,
        h('input', {
          id: 'gsConformTempo',
          type: 'checkbox',
          checked: state.prefs.conform_tempo,
          onchange: (e) => { state.prefs.conform_tempo = !!e.target.checked; },
        }),
        h('span', null, 'Conform Tempo to Target BPM')),
      state.prefs.conform_tempo && hasRecordings()
        ? h('div.gs-hint', { id: 'gsConformHint' }, 'Your recordings keep the tempo they were played in, so new parts are made at '
          + Math.round(getSessionContext().bpm) + ' BPM, the song\'s own.') : null,
      h('label.gs-check', null,
        h('input', {
          id: 'gsAutoSections',
          type: 'checkbox',
          checked: state.prefs.auto_sections,
          onchange: (e) => { state.prefs.auto_sections = !!e.target.checked; },
        }),
        h('span', null, 'Auto-Detect Sections (Verse→Build→Drop)')),
      h('label.gs-check', null,
        h('input', {
          id: 'gsRisersImpacts',
          type: 'checkbox',
          checked: state.prefs.risers_impacts,
          onchange: (e) => { state.prefs.risers_impacts = !!e.target.checked; },
        }),
        h('span', null, 'Risers & Impacts')),
      h('label.gs-check', null,
        h('input', {
          id: 'gsMpeEnabled',
          type: 'checkbox',
          checked: !!state.prefs.mpe_enabled,
          onchange: (e) => { state.prefs.mpe_enabled = !!e.target.checked; },
        }),
        h('span', null, 'MPE Expressive Clips (MPE synths)')),
      h('label.gs-check', null,
        h('input', {
          id: 'gsGroupedAlts',
          type: 'checkbox',
          checked: !!state.prefs.grouped_alternatives,
          onchange: (e) => { state.prefs.grouped_alternatives = !!e.target.checked; },
        }),
        h('span', null, 'Group Synth Alternatives (A/B Folders)')),
      h('div.gs-field', null,
        h('div.gs-field-row', null,
          h('label.gs-label', { for: 'gsFilterSweep' }, 'Filter Sweeps'),
          h('span.gs-val', { id: 'gsFilterSweepVal' }, state.prefs.filter_sweep_intensity + '%')),
        h('input.gs-range', {
          id: 'gsFilterSweep',
          type: 'range',
          min: '0',
          max: '100',
          step: '5',
          value: String(state.prefs.filter_sweep_intensity),
          oninput: (e) => {
            state.prefs.filter_sweep_intensity = Number(e.target.value);
            const v = $('#gsFilterSweepVal');
            if (v) v.textContent = state.prefs.filter_sweep_intensity + '%';
          },
        })),
      h('div.gs-field', null,
        h('div.gs-field-row', null,
          h('label.gs-label', { for: 'gsSidechainPump' }, 'Sidechain Pump'),
          h('span.gs-val', { id: 'gsSidechainPumpVal' }, state.prefs.sidechain_pump + '%')),
        h('input.gs-range', {
          id: 'gsSidechainPump',
          type: 'range',
          min: '0',
          max: '100',
          step: '5',
          value: String(state.prefs.sidechain_pump),
          oninput: (e) => {
            state.prefs.sidechain_pump = Number(e.target.value);
            const v = $('#gsSidechainPumpVal');
            if (v) v.textContent = state.prefs.sidechain_pump + '%';
          },
        })),
      h('div.gs-field', null,
        h('span.gs-label', null, 'Wobble LFO Rate'),
        wobbleSeg)));

    // 4. Actions & Target DAW Output card
    const hasRemix = !!(state.remix && Array.isArray(state.remix.tracks) && state.remix.tracks.length);
    const activeDeliveryMode = DELIVERY_MODES.find((m) => m.id === state.prefs.delivery_mode) || DELIVERY_MODES[0];
    const deliveryModeSeg = h('div.gs-seg.gs-seg-2', {
      id: 'gsDeliveryMode',
      role: 'radiogroup',
      'aria-label': 'Studio Delivery Mode',
    }, DELIVERY_MODES.map((m) => h('button.gs-seg-btn' + (activeDeliveryMode.id === m.id ? '.on' : ''), {
      type: 'button',
      'data-delivery-mode': m.id,
      'aria-pressed': activeDeliveryMode.id === m.id ? 'true' : 'false',
      onclick: () => { state.prefs.delivery_mode = m.id; render(); },
    }, m.label)));

    advBody.append(h('div.gs-card', null,
      h('div.gs-card-h', null, h('span', null, 'Manual Steps & DAW Output')),
      h('div.gs-field', null,
        h('span.gs-label', null, 'Studio Delivery Mode'),
        deliveryModeSeg,
        h('div.gs-hint', { id: 'gsDeliveryModeHint' }, activeDeliveryMode.desc)),
      h('div.gs-actions', null,
        h('button.gs-btn', {
          id: 'gsBtnAnalyze',
          type: 'button',
          disabled: state.busy,
          onclick: () => analyzeSong(),
        }, 'Analyze Song'),
        h('button.gs-btn.primary', {
          id: 'gsBtnBuild',
          type: 'button',
          disabled: state.busy,
          onclick: () => buildRemix(),
        }, 'Build Remix')),
      h('div.gs-actions', null,
        h('button.gs-btn' + (state.auditioning ? '.playing' : ''), {
          id: 'gsBtnAudition',
          type: 'button',
          disabled: state.busy || !hasRemix,
          onclick: () => auditionRemix(),
        }, state.auditioning ? '■ Stop Preview' : '▶ Audition'),
        h('button.gs-btn.ai', {
          id: 'gsBtnApplyStudio',
          type: 'button',
          disabled: state.busy || (!hasRemix && state.prefs.delivery_mode !== 'transform_existing_fx'),
          onclick: () => applyToStudio(),
        }, state.prefs.delivery_mode === 'transform_existing_fx' ? 'Transform Existing FX' : 'Apply to Studio')),
      h('div.gs-actions-full', null,
        h('button.gs-btn', {
          id: 'gsBtnExportAls',
          type: 'button',
          disabled: state.busy,
          onclick: () => exportAls(),
        }, 'Export Ableton .als'))));

    const advDetails = h('details.gs-adv-details', {
      id: 'gsAdvancedDetails',
      open: state.advancedOpen ? true : false,
      ontoggle: (e) => { state.advancedOpen = !!(e.target && e.target.open); },
    },
      h('summary.gs-adv-summary', null,
        h('span', null, 'Advanced Settings & Manual Controls'),
        h('span.gs-val', null, state.advancedOpen ? 'Hide ▴' : 'Customize ▾')),
      advBody);
    frag.append(advDetails);

    // Status / Error / Export feedback
    if (state.busy && state.busyLabel) {
      frag.append(h('div.gs-banner', { role: 'status' }, state.busyLabel));
    }
    if (state.error) {
      frag.append(h('div.gs-banner.err', { id: 'gsError', role: 'alert' }, state.error));
    }
    if (state.notice) {
      frag.append(h('div.gs-banner.ok', { id: 'gsNotice', role: 'status' }, state.notice));
    }
    if (state.exportResult && state.exportResult.path) {
      frag.append(h('div.gs-banner.ok', { id: 'gsExportBanner' },
        h('strong', null, 'Saved Ableton Live Set (.als)'),
        h('span.gs-path', null, state.exportResult.path),
        h('div.gs-hint', null,
          (state.exportResult.tracks_written || 0) + ' tracks · '
          + (state.exportResult.automation_points || 0) + ' automation points')));
    }

    // Blueprint summary (Detected Key, Real BPM, Audio-Scanned badge, Chord Progression & User Drum Groove)
    if (state.blueprint) {
      const bp = state.blueprint;
      const chordPreview = formatChordProgression(bp);
      const drumGrooveText = formatDrumGrooveSummary(bp);
      const bpBpm = bp.bpm || (getSessionContext().bpm);
      const hasSections = Array.isArray(bp.sections) && bp.sections.length > 0;
      if (hasSections || chordPreview || drumGrooveText || bp.root || bp.detected_from_audio) {
        frag.append(h('div.gs-card', { id: 'gsBlueprintCard' },
          h('div.gs-card-h', null,
            h('span', null, 'Scanned Song Blueprint'),
            bp.detected_from_audio
              ? h('span.gs-badge.scanned', { id: 'gsAudioScannedBadge' }, 'Audio-Scanned')
              : null),
          h('div.gs-field-row', { id: 'gsBlueprintKeyBpm' },
            h('span.gs-val', null, (bp.root || 'A') + ' ' + (bp.scale || 'Minor') + ' · ' + bpBpm + ' BPM'),
            bp.bars ? h('span.gs-track-meta', null, bp.bars + ' bars') : null),
          chordPreview
            ? h('div.gs-chord-preview', { id: 'gsChordPreview' }, chordPreview)
            : null,
          drumGrooveText
            ? h('div.gs-groove-summary', { id: 'gsDrumGrooveSummary' }, drumGrooveText)
            : null,
          hasSections
            ? h('div.gs-chips', null,
              bp.sections.map((sec, i) => {
                const at = HX.songParts.section(sec, i);
                const name = at.name;
                const cls = name.toLowerCase().includes('drop') ? '.drop'
                  : (name.toLowerCase().includes('build') ? '.buildup' : '');
                return h('span.gs-chip' + cls, null, name + ' ' + at.bars + (at.bars === 1 ? ' bar' : ' bars'));
              }))
            : null));
      }
    }

    // Built tracks preview + inline Human-First feedback bar
    if (hasRemix) {
      const autoCurves = state.remix.automation || state.remix.automation_curves || {};
      const curveCount = Object.keys(autoCurves).length;
      const remixActionId = state.remix.action_id || ('remix_' + state.prefs.genre + '_' + state.prefs.substyle);
      const fbWidget = renderHumanFeedbackRow('remix', remixActionId, {
        genre: state.prefs.genre,
        substyle: state.prefs.substyle,
        role: 'full_remix',
      });
      frag.append(h('div.gs-card', { id: 'gsRemixPreview' },
        h('div.gs-card-h', null,
          h('span', null, 'Generated Remix Tracks'),
          h('span.gs-val', null, state.remix.tracks.length + ' MIDI')),
        h('div.gs-track-list', null,
          state.remix.tracks.map((tr) => h('div.gs-track-row', null,
            h('span.gs-track-name', null, tr.name || tr.role || 'Track'),
            h('span.gs-track-meta', null, ((tr.notes && tr.notes.length) || 0) + (tr.notes && tr.notes.length === 1 ? ' note' : ' notes'))))),
        curveCount > 0 ? h('div.gs-hint', null, curveCount + ' continuous automation curves ready (filter, wash, sidechain, wobble, risers).') : null,
        fbWidget));
    }

    return frag;
  }

  function renderHumanFeedbackRow(tool, actionId, context) {
    if (HX.humanFeel && typeof HX.humanFeel.renderFeedbackBar === 'function') {
      return HX.humanFeel.renderFeedbackBar(tool, actionId, { context });
    }
    const status = h('span.gs-hint', { id: 'gsFbStatus_' + tool, role: 'status', 'aria-live': 'polite' });
    const btns = [];
    const send = async (rating, tags, label) => {
      btns.forEach((b) => { b.disabled = true; });
      status.className = 'gs-hint';
      status.textContent = 'Saving…';
      let saved = false;
      try {
        const data = await apiPost('/api/daw/human-feel/feedback', {
          ...contextIds(),
          tool,
          action_id: actionId,
          rating,
          tags,
          context: context || {},
        });
        saved = !!(data && data.ok);
      } catch (_) { /* refused or no answer: not saved */ }
      btns.forEach((b) => { b.disabled = false; });
      status.className = saved ? 'gs-hint' : 'gs-banner err';
      status.textContent = saved
        ? 'Saved (' + label + ') — AI will adapt next take'
        : 'Could not save feedback — retry';
    };
    const btn = (id, text, rating, tags, label) => {
      const b = h('button.gs-btn', { type: 'button', 'data-fb': id, onclick: () => send(rating, tags, label) }, text);
      btns.push(b);
      return b;
    };
    return h('div.gs-field', { 'data-gs-feedback': tool },
      h('span.gs-label', null, 'Human Feel Feedback'),
      h('div.gs-actions', null,
        btn('love', '♥ Love', 1, ['loved_groove'], 'Love'),
        btn('tweak', '✎ Tweak', 0, ['more_space'], 'Tweak'),
        btn('too_robotic', 'Too Robotic', -1, ['too_robotic', 'keep_my_timing'], 'Too Robotic'),
        btn('too_busy', 'Too Busy', -1, ['too_busy', 'more_space'], 'Too Busy')),
      status);
  }

  async function regenerateSelectionPart() {
    const sg = state.selectionGen;
    if (sg.busy) return null;
    sg.busy = true;
    sg.error = '';
    render();
    const ctx = getSessionContext();
    try {
      const p = {
        ...contextIds(),
        start_bar: Math.max(1, Number(sg.start_bar) || 1),
        end_bar: Math.max(Number(sg.start_bar) || 1, Number(sg.end_bar) || 4),
        role: sg.role || 'drums',
        genre_preset: sg.genre_preset || 'indie',
        prompt: sg.prompt || '',
        num_takes: Math.max(1, Math.min(3, Number(sg.num_takes) || 3)),
        follow_human_groove: !!sg.follow_human_groove,
        include_midi: !!sg.include_midi,
        bpm: ctx.bpm,
        beats_per_bar: beatsPerBar(),
        root: ctx.root,
        scale: ctx.scale,
      };
      if (HX.aiPrompt && HX.aiPrompt.hearSelection) Object.assign(p, await HX.aiPrompt.hearSelection(p));
      const data = await apiPost('/api/daw/generate/selection', p);
      if (!data || !data.ok) throw new Error((data && data.error) || 'Selection generation failed');
      sg.result = data;
      return data;
    } catch (err) {
      sg.error = (err && err.message) || 'Selection generation failed';
      return null;
    } finally {
      sg.busy = false;
      render();
    }
  }

  /* One builder for both places that add takes: ask_ai_selection.js owns the track shape and undo step */
  function applySelectionTakeLane(lane) {
    if (typeof HX.addAiTakeLane === 'function') return HX.addAiTakeLane(lane);
    if (HX.toast) HX.toast('Take lanes are unavailable right now', 2200);
    return false;
  }

  function renderComposeTab() {
    const ctx = getSessionContext();
    const sg = state.selectionGen;
    const selRoles = [
      { id: 'drums', label: 'Drums' },
      { id: 'bass', label: 'Bass' },
      { id: 'guitar', label: 'Guitar' },
      { id: 'keys', label: 'Keys' },
      { id: 'synth', label: 'Synth' },
      { id: 'percussion', label: 'Percussion' },
      { id: 'sample_loop', label: 'Loop Pattern (MIDI)' },
      { id: 'one_shot', label: 'One-Shot Pattern (MIDI)' },
    ];
    const selGenres = [
      { id: 'indie', label: 'Warm Indie Pop' },
      { id: 'lofi', label: 'Lo-Fi Chill' },
      { id: 'neosoul', label: 'Neo-Soul' },
      { id: 'house', label: 'Deep House' },
      { id: 'funk', label: 'Funk Groove' },
      { id: 'trap', label: 'Trap / 808' },
      { id: 'synthwave', label: 'Synthwave' },
      { id: 'ambient', label: 'Ambient / Film' },
      { id: 'dubstep', label: 'Melodic Dubstep' },
    ];
    const lanes = (sg.result && Array.isArray(sg.result.take_lanes)) ? sg.result.take_lanes : [];
    const hfState = HX.humanFeel && typeof HX.humanFeel.getState === 'function' ? HX.humanFeel.getState() : null;
    const hfBadge = hfState
      ? ('Human ' + Math.round((Number.isFinite(hfState.human_feel_preserve) ? hfState.human_feel_preserve : 0.85) * 100) + '% · ' + (hfState.ai_support_level || 'bandmate'))
      : 'Human-First';

    /* The pills, the note box and the groove line change in place: drawing the sidebar again would drop the focus */
    const promptInput = h('input.gs-input', {
      id: 'gsSelPrompt',
      type: 'text',
      'aria-label': 'Feel note for the new takes',
      placeholder: 'Optional feel note (e.g. laid-back brush groove)…',
      value: sg.prompt || '',
      oninput: (e) => { sg.prompt = e.target.value; },
    });
    const ai = HX.aiPrompt;   /* from ask_ai_selection.js */
    const mood = ai ? ai.buildMoodPills(promptInput, 'gs-mood', (text) => { sg.prompt = text; }) : null;
    const grooveText = () => (ai ? ai.grooveLine(sg.follow_human_groove) : 'Never overwrites human tracks');
    const groove = h('div.gs-groove', { id: 'gsSelGroove', role: 'status' }, grooveText());

    return h('div.gs-tab-body', null,
      h('div.gs-card', null,
        h('div.gs-card-h', null,
          h('span', null, 'Compose & Add Instrument'),
          h('span.gs-val', null, ctx.root + ' ' + ctx.scale + ' · ' + ctx.bpm + ' BPM')),
        h('div.gs-hint', null,
          'Launch HypnoDAW’s built-in Generative Music composer or insert a key- and tempo-locked MIDI instrument part at the playhead.'),
        h('div.gs-actions-full', null,
          h('button.gs-btn.primary', {
            id: 'gsBtnOpenCreate',
            type: 'button',
            onclick: () => {
              const tabCreate = $('#tabCreate');
              if (tabCreate) tabCreate.hidden = false;
              if (HX.setView) HX.setView('create');
              else if (HX.toast) HX.toast('Compose view unavailable', 1800);
            },
          }, '✦ Open Full Compose Studio'),
          h('button.gs-btn.ai', {
            id: 'gsBtnAddAiPart',
            type: 'button',
            onclick: () => {
              if (HX.openAiPartModal) HX.openAiPartModal();
              else if (HX.toast) HX.toast('Add Instrument Part tool unavailable', 1800);
            },
          }, '+ Add Instrument Part at Playhead'))),
      h('div.gs-card', { id: 'gsSelectionGenCard' },
        h('div.gs-card-h', null,
          h('span', null, 'Regenerate Selection (Take Lanes)'),
          h('button.gs-link-btn', {
            id: 'gsBtnHumanFeelOpen',
            type: 'button',
            onclick: () => { if (HX.humanFeel && HX.humanFeel.open) HX.humanFeel.open(); },
          }, hfBadge)),
        h('div.gs-field-row', null,
          h('label.gs-label', { for: 'gsSelStartBar' }, 'Start Bar'),
          h('input.gs-input.gs-input-bpm', {
            id: 'gsSelStartBar',
            type: 'number',
            min: '1',
            max: '999',
            value: String(sg.start_bar),
            onchange: (e) => {
              sg.start_bar = Math.max(1, Number(e.target.value) || 1);
              if (sg.end_bar < sg.start_bar) sg.end_bar = sg.start_bar;
            },
          }),
          h('label.gs-label', { for: 'gsSelEndBar' }, 'End Bar'),
          h('input.gs-input.gs-input-bpm', {
            id: 'gsSelEndBar',
            type: 'number',
            min: '1',
            max: '999',
            value: String(sg.end_bar),
            onchange: (e) => {
              sg.end_bar = Math.max(sg.start_bar, Number(e.target.value) || sg.start_bar);
            },
          })),
        h('div.gs-field', null,
          h('label.gs-label', { for: 'gsSelRole' }, 'Role'),
          h('select.gs-select', {
            id: 'gsSelRole',
            onchange: (e) => { sg.role = e.target.value; },
          }, selRoles.map((r) => h('option', { value: r.id, selected: r.id === sg.role }, r.label)))),
        h('div.gs-field', null,
          h('label.gs-label', { for: 'gsSelGenre' }, 'Genre Preset'),
          h('select.gs-select', {
            id: 'gsSelGenre',
            onchange: (e) => { sg.genre_preset = e.target.value; },
          }, selGenres.map((g) => h('option', { value: g.id, selected: g.id === sg.genre_preset }, g.label)))),
        h('div.gs-field', null,
          promptInput,
          mood ? mood.el : null),
        h('label.gs-check', null,
          h('input', {
            id: 'gsSelFollowHuman',
            type: 'checkbox',
            checked: !!sg.follow_human_groove,
            onchange: (e) => { sg.follow_human_groove = !!e.target.checked; groove.textContent = grooveText(); },
          }),
          h('span', null, 'Follow Human Groove (non-destructive take lanes)')),
        groove,
        h('div.gs-actions-full', null,
          h('button.gs-btn.primary', {
            id: 'gsBtnRegenerateSelection',
            type: 'button',
            disabled: sg.busy,
            onclick: () => regenerateSelectionPart(),
          }, sg.busy ? 'Generating Takes…' : '↻ Regenerate Selection')),
        sg.error ? h('div.gs-banner.err', null, sg.error) : null,
        lanes.length ? h('div.gs-track-list', { id: 'gsSelTakeLanes' },
          lanes.map((lane) => h('div.gs-track-row', null,
            h('span.gs-track-name', null, lane.label || lane.lane_name),
            h('button.gs-btn', {
              type: 'button',
              onclick: () => applySelectionTakeLane(lane),
            }, '+ Take Lane')))) : null,
        lanes.length && ai && ai.followedNote && ai.followedNote(sg.result) ? h('div.gs-hint', null, ai.followedNote(sg.result).trim()) : null,
        lanes.length ? renderHumanFeedbackRow('selection_generate', sg.result.action_id || 'sel_take', {
          role: sg.role,
          genre: sg.genre_preset,
        }) : null));
  }

  function renderEnginesTab() {
    const pal = (state.status && state.status.palette) || {};
    const palReport = getPaletteReport();
    const rec = palReport && palReport.recommendation;
    const synths = normalizePaletteEntries(pal.synths || pal.plugins || (palReport && palReport.synths), DEFAULT_SYNTHS);
    const models = normalizePaletteEntries(pal.models || pal.ai_models || (palReport && palReport.models), DEFAULT_AI_MODELS);
    const genreLabel = getCurrentGenreLabel();
    const nodes = [];

    // 1. Smart Plugin Advisor: Best Installed Tools for [Genre]
    if (rec) {
      const chain = (rec.selected_chain && typeof rec.selected_chain === 'object') ? rec.selected_chain : {};
      const upgrades = Array.isArray(rec.licensed_upgrades) ? rec.licensed_upgrades : [];
      const upgradeByRole = {};
      upgrades.forEach((u) => {
        if (u && u.role) upgradeByRole[String(u.role)] = u;
      });
      const chainKeys = Object.keys(chain);
      const toolRows = [];

      if (chainKeys.length) {
        chainKeys.forEach((role) => {
          const entry = chain[role];
          if (!entry || !entry.plugin) return;
          const upg = upgradeByRole[role];
          const tier = entry.tier || (upg ? 'licensed' : 'stock');
          const whyText = (upg && upg.why) || (entry.beats_free || tier === 'licensed' ? entry.why : '') || entry.why || '';
          toolRows.push(h('div.gs-advisor-row', { 'data-advisor-role': role },
            h('div.gs-advisor-top', null,
              h('div.gs-advisor-left', null,
                h('span.gs-advisor-role', null, humanizeRole(role)),
                h('span.gs-engine-name', null, entry.plugin)),
              renderTierBadge(tier)),
            whyText ? h('div.gs-advisor-why', null, whyText) : null));
        });
      } else if (upgrades.length) {
        upgrades.forEach((upg) => {
          if (!upg || !upg.plugin) return;
          toolRows.push(h('div.gs-advisor-row', { 'data-advisor-role': upg.role || '' },
            h('div.gs-advisor-top', null,
              h('div.gs-advisor-left', null,
                h('span.gs-advisor-role', null, humanizeRole(upg.role)),
                h('span.gs-engine-name', null, upg.plugin)),
              renderTierBadge('licensed')),
            upg.why ? h('div.gs-advisor-why', null, upg.why) : null));
        });
      }

      if (toolRows.length || rec.summary) {
        nodes.push(h('div.gs-card', { id: 'gsBestToolsCard' },
          h('div.gs-card-h', null,
            h('span', null, 'Best Installed Tools for ' + genreLabel)),
          rec.summary ? h('div.gs-hint', null, rec.summary) : null,
          toolRows.length ? h('div.gs-track-list', null, toolRows) : null));
      }

      // 2. Recommended Free / Open-Source Downloads
      const missingFree = Array.isArray(rec.missing_free_recommendations) ? rec.missing_free_recommendations : [];
      nodes.push(h('div.gs-card', { id: 'gsFreeDownloadsCard' },
        h('div.gs-card-h', null,
          h('span', null, 'Recommended Free / Open-Source Downloads'),
          h('span.gs-val', null, String(missingFree.length))),
        missingFree.length
          ? h('div.gs-track-list', null,
            missingFree.map((item) => {
              const safeUrl = isSafeExternalUrl(item.url) ? item.url.trim() : '';
              return h('div.gs-advisor-row.gs-rec-row', { 'data-free-id': item.id || item.name || '' },
                h('div.gs-advisor-top', null,
                  h('div.gs-advisor-left', null,
                    h('span.gs-engine-name', null, item.name || item.id || 'Free Plugin'),
                    item.role ? h('span.gs-advisor-role', null, humanizeRole(item.role)) : null),
                  renderTierBadge('free')),
                item.why ? h('div.gs-advisor-why', null, item.why) : null,
                safeUrl ? h('div.gs-advisor-foot', null,
                  item.license ? h('span.gs-hint', null, item.license) : h('span'),
                  h('a.gs-dl-link', {
                    href: safeUrl,
                    target: '_blank',
                    rel: 'noopener',
                  }, 'Download ↗')) : null);
            }))
          : h('div.gs-hint', null, 'All recommended Free / Open-Source plugins for ' + genreLabel + ' are installed.')));
    }

    nodes.push(
      h('div.gs-card', null,
        h('div.gs-card-h', null,
          h('span', null, 'Local Synth & FX Palette'),
          h('button.gs-btn', {
            id: 'gsBtnRefreshEngines',
            type: 'button',
            onclick: () => refreshStatus(),
          }, 'Refresh')),
        h('div.gs-track-list', null,
          synths.map((item) => h('div.gs-engine-row', null,
            h('span.gs-engine-name', null, item.name),
            h('span.gs-badge' + (item.available ? '.ready' : '.missing'), null, item.available ? 'Installed' : 'Not found'))))),
      h('div.gs-card', null,
        h('div.gs-card-h', null, h('span', null, 'Local & Cloud AI Models')),
        h('div.gs-track-list', null,
          models.map((item) => h('div.gs-engine-row', null,
            h('span.gs-engine-name', null, item.name),
            h('span.gs-badge' + (item.available ? '.ready' : '.missing'), null, item.available ? 'Ready' : 'Fallback'))))),
      h('div.gs-hint', null,
        'Active DAW target: ' + (state.activeDaw === 'live' ? 'Ableton Live' : 'HypnoDAW') + '.'));

    return h('div.gs-tab-body', null, nodes);
  }

  function render() {
    const sidebar = $('#genSidebar');
    if (!sidebar || !state.allowed || state.disabledForDaw === 'reaper') return;
    sidebar.innerHTML = '';

    const dawLabel = state.activeDaw === 'live' ? 'Ableton Live' : 'Studio';
    const head = h('div.gs-head', null,
      h('div.gs-title', null,
        h('span.gs-title-spark', { 'aria-hidden': 'true' }, '✦'),
        h('span', null, 'Generative AI')),
      h('span.gs-daw-pill', null, dawLabel),
      h('button.gs-close', {
        id: 'gsBtnClose',
        type: 'button',
        'aria-label': 'Close Generative AI Sidebar',
        onclick: () => closeSidebar(),
      }, '×'));

    const tabs = h('div.gs-tabs', { role: 'tablist', 'aria-label': 'Generative AI Studio tabs' }, [
      { id: 'transform', label: 'Transform' },
      { id: 'compose', label: 'Compose' },
      { id: 'engines', label: 'Engines' },
    ].map((t) => h('button.gs-tab' + (state.tab === t.id ? '.on' : ''), {
      type: 'button',
      role: 'tab',
      'data-gs-tab': t.id,
      'aria-selected': state.tab === t.id ? 'true' : 'false',
      onclick: () => setTab(t.id),
    }, t.label)));

    const body = h('div.gs-body', null,
      state.tab === 'transform' ? renderTransformTab()
        : (state.tab === 'compose' ? renderComposeTab() : renderEnginesTab()));

    sidebar.append(head, tabs, body);
  }

  /* ── Wiring & Initialization ── */
  function bindControls() {
    const tog = $('#togGenSidebar');
    if (tog && !tog._gsBound) {
      tog._gsBound = true;
      tog.addEventListener('click', () => toggleSidebar());
    }
    const viewItem = $('#btnViewToggleGenSidebar');
    if (viewItem && !viewItem._gsBound) {
      viewItem._gsBound = true;
      viewItem.addEventListener('click', () => {
        toggleSidebar();
        const pop = $('#viewPop');
        if (pop) pop.hidden = true;
      });
    }
    if (!keyListenerBound && typeof document !== 'undefined') {
      keyListenerBound = true;
      document.addEventListener('keydown', (e) => {
        if (HX.modalOpen() || HX.noEngineScreen()) return;
        const isEditable = (el) => !!(el && (
          /^(INPUT|TEXTAREA|SELECT)$/.test(String(el.tagName || '').toUpperCase()) ||
          el.isContentEditable
        ));
        if (isEditable(e && e.target) || isEditable(document.activeElement)) return;
        if (!state.allowed || state.disabledForDaw === 'reaper') return;
        const isG = e.code === 'KeyG' || e.key === 'g' || e.key === 'G' || e.key === '©';
        if (e.altKey && (e.metaKey || e.ctrlKey) && isG) {
          e.preventDefault();
          toggleSidebar();
        }
      });
    }
  }

  async function init() {
    state.customPresets = loadCustomPresets();
    bindControls();
    syncVisibility();
    if (!initPromise) {
      initPromise = refreshStatus().finally(() => { initPromise = null; });
    }
    return initPromise;
  }

  /* The Human Timing Anchor switch in the Human Feel drawer sets where new takes start from */
  if (typeof HX.on === 'function') {
    HX.on('human-feel-nuance', (n) => {
      const on = !(n && n.timing === false);
      if (state.selectionGen.follow_human_groove === on) return;
      state.selectionGen.follow_human_groove = on;
      const box = $('#gsSelFollowHuman');
      if (!box) return;
      box.checked = on;
      const line = $('#gsSelGroove');
      if (line && HX.aiPrompt) line.textContent = HX.aiPrompt.grooveLine(on);
    });
  }

  HX.genSidebar = {
    init,
    open: openSidebar,
    close: closeSidebar,
    toggle: toggleSidebar,
    setTab,
    getState: () => state,
    refreshStatus,
    collectSessionAudioSources,
    analyzeSong,
    buildRemix,
    oneClickAutoRemix,
    getPresets: getAllPresets,
    applyPreset,
    saveCustomPreset,
    deleteCustomPreset,
    audition: auditionRemix,
    stopAudition,
    applyToStudio,
    exportAls,
    regenerateSelectionPart,
    applySelectionTakeLane,
  };

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => { init(); });
    } else {
      init();
    }
  }
})();
