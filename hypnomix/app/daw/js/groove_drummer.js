/* HypnoDAW · Groove Drummer (Virtual Session Drummer, Seed Groove DNA & Audio-to-Kit Slicer).
   Self-contained Studio module:
     - Exposes HX.openGrooveDrummer() and HX.grooveDrummer
     - Auto-mounts "🥁 Groove Drummer" into the view toolbars directly below #transport (.arr-tools in Arrange View
       and .sg-bar in Session View) + Create ▾ menu
     - Supports 12 authentic styles, 4 editable song structures, 2D X-Y Complexity x Energy pad,
       Swing, Laid-Back Pocket (ms), Humanize, Turnaround Fills, Seed From MIDI/Audio Clip with inline
       session Track/Clip picker, Pull Samples From Audio Clip (Sliced SFZ Kit) vs Groove Only + New Kit vs
       Keep Current Kit, WebAudio Groove + Turnaround audition, and 1-click undoable arrangement generation. */
(function () {
  'use strict';

  const DEFAULT_STYLES = [
    { id: 'indie_pocket',     label: 'Indie Studio Pocket',       subtitle: 'Warm organic groove, ghost snares, chorus ride', bpm: 98,  swing: 0.08, pocket_ms: 5,  complexity: 0.48, energy: 0.56 },
    { id: 'neo_soul_dilla',   label: 'Neo-Soul / Laid-Back',      subtitle: 'Swung 16ths, +14 ms late snare pocket, lush ghosts', bpm: 86,  swing: 0.34, pocket_ms: 14, complexity: 0.58, energy: 0.50 },
    { id: 'boom_bap',         label: 'Golden-Era Boom Bap',       subtitle: '62% swing, punchy syncopated kick, crisp fills', bpm: 90,  swing: 0.38, pocket_ms: 8,  complexity: 0.54, energy: 0.62 },
    { id: 'funk_break',       label: '70s Funk & Clyde Pocket',   subtitle: 'Linear ghost-snare funk, barked open-hat lifts', bpm: 104, swing: 0.16, pocket_ms: 6,  complexity: 0.68, energy: 0.64 },
    { id: 'house_groove',     label: 'Deep / Classic House',      subtitle: '4-on-the-floor kick, offbeat open hat, snare builds', bpm: 124, swing: 0.18, pocket_ms: 3,  complexity: 0.52, energy: 0.68 },
    { id: 'psych_motorik',    label: 'Hypnotic Motorik / Kraut',  subtitle: 'Driving steady 8th pulse, tom & crash builds', bpm: 126, swing: 0.02, pocket_ms: 0,  complexity: 0.46, energy: 0.64 },
    { id: 'lofi_tape',        label: 'Lo-Fi Chillhop',            subtitle: 'Lazy swung dusty groove, rimshot verses', bpm: 80,  swing: 0.30, pocket_ms: 11, complexity: 0.42, energy: 0.42 },
    { id: 'pop_modern',       label: 'Modern Pop / Funk-Pop',     subtitle: 'Tight pocket verse, driving chorus, riser build', bpm: 114, swing: 0.09, pocket_ms: 3,  complexity: 0.50, energy: 0.64 },
    { id: 'breakbeat_jungle', label: 'Amen / Breakbeat Roller',   subtitle: 'Syncopated breakbeat slices & chop turnarounds', bpm: 164, swing: 0.04, pocket_ms: 2,  complexity: 0.72, energy: 0.74 },
    { id: 'trap_halftime',    label: 'Half-Time / Bounce',        subtitle: 'Beat-3 snare, rolling triplet hat bursts', bpm: 140, swing: 0.06, pocket_ms: 4,  complexity: 0.56, energy: 0.66 },
    { id: 'motown_soul',      label: '60s Soul / Tambourine',     subtitle: 'Four-on-the-snare drive, melodic tom fills', bpm: 118, swing: 0.14, pocket_ms: 5,  complexity: 0.52, energy: 0.64 },
    { id: 'brushes_ballad',   label: 'Intimate Slow Ballad',      subtitle: 'Cross-stick verse pocket, big chorus lift', bpm: 72,  swing: 0.18, pocket_ms: 9,  complexity: 0.40, energy: 0.44 },
  ];

  const DEFAULT_ARRANGEMENTS = {
    full_song: {
      id: 'full_song', label: 'Full Song (64b)',
      sections: [
        { name: 'Intro', role: 'intro', bars: 4 },
        { name: 'Verse 1', role: 'verse', bars: 8 },
        { name: 'Pre-Chorus', role: 'pre_chorus', bars: 4 },
        { name: 'Chorus 1', role: 'chorus', bars: 8 },
        { name: 'Verse 2', role: 'verse', bars: 8, energy_offset: 0.06, complexity_offset: 0.08 },
        { name: 'Pre-Chorus', role: 'pre_chorus', bars: 4, energy_offset: 0.04, complexity_offset: 0.04 },
        { name: 'Chorus 2', role: 'chorus', bars: 8, energy_offset: 0.06, complexity_offset: 0.05 },
        { name: 'Bridge', role: 'bridge', bars: 8 },
        { name: 'Chorus 3', role: 'chorus', bars: 8, energy_offset: 0.12, complexity_offset: 0.10 },
        { name: 'Outro', role: 'outro', bars: 4 },
      ],
    },
    jam_sketch: {
      id: 'jam_sketch', label: 'Jam Sketch (48b)',
      sections: [
        { name: 'Count-In / Intro', role: 'intro', bars: 4 },
        { name: 'Verse Groove', role: 'verse', bars: 16 },
        { name: 'Chorus Lift', role: 'chorus', bars: 16 },
        { name: 'Breakdown', role: 'bridge', bars: 8 },
        { name: 'Outro', role: 'outro', bars: 4 },
      ],
    },
    short_hook: {
      id: 'short_hook', label: 'Short Hook (24b)',
      sections: [
        { name: 'Intro', role: 'intro', bars: 4 },
        { name: 'Verse', role: 'verse', bars: 8 },
        { name: 'Chorus', role: 'chorus', bars: 8 },
        { name: 'Outro', role: 'outro', bars: 4 },
      ],
    },
    endless_pocket: {
      id: 'endless_pocket', label: 'Endless Pocket (32b)',
      sections: [
        { name: 'Groove A', role: 'verse', bars: 8 },
        { name: 'Groove B', role: 'verse', bars: 8, energy_offset: 0.08, complexity_offset: 0.10 },
        { name: 'Turnaround Lift', role: 'pre_chorus', bars: 8, energy_offset: 0.06, complexity_offset: 0.12 },
        { name: 'Peak Groove', role: 'chorus', bars: 8, energy_offset: 0.10, complexity_offset: 0.08 },
      ],
    },
  };

  const DEFAULT_KIT_PRESETS = [
    { id: 'studio_acoustic', label: 'Studio Acoustic', subtitle: 'Balanced maple shells & bronze cymbals' },
    { id: 'tight_indie_dry', label: 'Tight Indie Dry', subtitle: 'Damped studio heads & crisp pocket snare' },
    { id: 'dusty_boombap',   label: 'Dusty Boom-Bap',  subtitle: 'Warm tape punch & rolled-off tops' },
    { id: 'warm_club',       label: 'Warm Club',       subtitle: 'Deep sub kick & snappy modern tops' },
    { id: 'vintage_70s',     label: 'Vintage 70s',     subtitle: 'Open resonant funk shells & dark cymbals' },
  ];

  const ROLE_COLORS = {
    intro: '#6f93ab',
    verse: '#5f8f92',
    pre_chorus: '#c99a3a',
    chorus: '#d46a52',
    bridge: '#9b72aa',
    outro: '#7b848c',
  };

  const state = {
    open: false,
    styles: DEFAULT_STYLES.slice(),
    arrangements: DEFAULT_ARRANGEMENTS,
    kitPresets: DEFAULT_KIT_PRESETS.slice(),
    style: 'indie_pocket',
    arrangement: 'full_song',
    sections: DEFAULT_ARRANGEMENTS.full_song.sections.map((s) => Object.assign({}, s)),
    syncBpm: true,
    bpm: 98,
    complexity: 0.50,
    energy: 0.58,
    swing: 0.12,
    pocket_ms: 6,
    humanize: 0.55,
    fill_amount: 0.55,
    variation: 0.45,
    seed: 42,
    seed_mode: 'none',       // 'none' | 'midi_clip' | 'audio_clip'
    kit_mode: 'new_kit',     // 'sliced_from_audio' | 'new_kit' | 'current_kit'
    kit_preset: 'studio_acoustic',
    selected_source_key: '', // 'trackId::clipId'
    seed_dna: null,
    seed_audio_path: '',
    seed_name: '',
    sliced_kit: null,
    previewSong: null,
    auditioning: false,
    auditionPending: false,
    busy: false,
    statusMsg: '',
    errorMsg: '',
  };

  let overlayEl = null;
  let returnFocusEl = null;
  let animateOpen = false;
  let audioCtx = null;
  let noiseBuffer = null;
  let auditionTimers = [];
  let activeNodes = [];
  let activeOpenHatGain = null;
  let hxEventsBound = false;
  let mountWrapped = false;

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function authHeaders(extra) {
    const hdrs = Object.assign({}, extra || {});
    if (typeof window !== 'undefined' && window.HX_TOKEN && window.HX_TOKEN !== '__TOKEN__') {
      hdrs['X-Hypnomix'] = window.HX_TOKEN;
    }
    return hdrs;
  }

  /* A song with several tempos (a recording played without a click) keeps them all: one tempo of the drummer's own would
     take the bars away from under the recording, so there the drums always follow the song. */
  const manyTempos = () => !!(window.HX && window.HX.grid && window.HX.grid.many && window.HX.grid.many());
  const synced = () => state.syncBpm || manyTempos();
  function keepsTheSongsTempos() {
    if (!manyTempos()) return false;
    window.HX.toast('This song has more than one tempo. The drums follow them, bar by bar.');
    renderModal();
    return true;
  }
  /* how many beats of its notes a clip holds */
  const clipBeats = (clip) => { const n = Number(clip && clip.len) || 4; return manyTempos() ? window.HX.noteLen(clip.start, n) : n; };

  function effectiveBpm() {
    const HX = window.HX;
    if (synced() && HX && HX.S && HX.S.session && Number.isFinite(HX.S.session.tempo)) {
      return clamp(Math.round((HX.grid && HX.grid.playedTempo ? HX.grid.playedTempo() : HX.S.session.tempo) * 100) / 100, 50, 200);
    }
    return clamp(Number(state.bpm) || 98, 50, 200);
  }

  function totalBarsOfSections() {
    return (state.sections || []).reduce((acc, s) => acc + (parseInt(s.bars, 10) || 4), 0);
  }

  /* ── Scoped CSS injection (never touches app.css): larger typography, cards, controls & zero empty grid slots ── */
  function injectStyles() {
    if (typeof document === 'undefined' || !document.head || document.getElementById('hxGrooveDrummerStyle')) return;
    const stEl = document.createElement('style');
    stEl.id = 'hxGrooveDrummerStyle';
    stEl.textContent = `
      .gd-topbtn { display: inline-flex; align-items: center; gap: 5px; font-weight: 600; padding: 0 9px; border-radius: 5px; flex-shrink: 0; white-space: nowrap; }
      .arr-tools .gd-topbtn { border-color: var(--acc, #f5a623); border-color: color-mix(in srgb, var(--acc, #f5a623) 42%, var(--line2, rgba(255,255,255,0.16))); color: var(--tx0, #f2eee6); }
      .sg-bar .gd-topbtn { border-color: var(--acc, #f5a623); border-color: color-mix(in srgb, var(--acc, #f5a623) 42%, var(--line2, rgba(255,255,255,0.16))); color: var(--tx0, #f2eee6); }
      .gd-overlay { position: fixed; inset: 0; z-index: 240; background: rgba(8,8,10,0.72); backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px); animation: hxFadeIn 140ms cubic-bezier(.2,.8,.2,1); display: flex; align-items: center; justify-content: center; padding: 18px; }
      .gd-overlay[hidden] { display: none !important; }
      .gd-modal { width: min(1220px, 96vw); max-height: 92vh; overflow: hidden; background: var(--bg1, #1b1918); color: var(--tx0, #f4f0e8); border: 1px solid var(--line2, rgba(255,255,255,0.15)); border-radius: 14px; box-shadow: var(--elev-3, 0 24px 64px rgba(0,0,0,.62)); animation: hxModalIn 140ms cubic-bezier(.2,.8,.2,1); padding: 0; display: flex; flex-direction: column; gap: 0; font-size: 14px; line-height: 1.4; }
      .gd-modal:focus { outline: none; }
      @keyframes hxFadeIn { from { opacity: 0; } to { opacity: 1; } }
      @keyframes hxModalIn { from { opacity: 0; transform: translateY(6px) scale(0.985); } to { opacity: 1; transform: translateY(0) scale(1); } }
      @media (prefers-reduced-motion: reduce) {
        .gd-overlay, .gd-modal { animation: none; }
      }
      .gd-hdr, .gd-head { flex: none; display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; border-bottom: 1px solid var(--line2, rgba(255,255,255,0.10)); padding: 18px 26px 12px; background: var(--bg1, #1b1918); }
      .gd-hdr h2 { margin: 0; font-size: 19px; font-weight: 700; letter-spacing: 0.01em; color: var(--tx0, #fff); }
      .gd-hdr p { margin: 4px 0 0; color: var(--tx2, #c7c1b8); font-size: 13.5px; }
      .gd-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; padding: 16px 26px; display: flex; flex-direction: column; gap: 16px; }
      .gd-sec-hdr { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
      .gd-lbl { font-size: 13.5px; font-weight: 700; letter-spacing: 0.02em; color: var(--tx0, #e5dfd5); }
      .gd-sub-lbl { font-size: 12.5px; color: var(--tx2, #b9b2a7); font-weight: 500; }
      .gd-seed-box { background: var(--bg2, rgba(255,255,255,0.04)); border: 1px solid var(--line2, rgba(255,255,255,0.11)); border-radius: 11px; padding: 14px 16px; display: flex; flex-direction: column; gap: 12px; }
      .gd-row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
      .gd-seed-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 9px; }
      .gd-kitmode-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; }
      .gd-kits-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(170px, 100%), 1fr)); gap: 9px; }
      @media (max-width: 920px) {
        .gd-seed-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
        .gd-kitmode-grid { grid-template-columns: 1fr; }
      }
      .gd-chip { background: var(--bg2, rgba(255,255,255,0.065)); color: var(--tx0, #f4f0e8); border: 1px solid var(--line2, rgba(255,255,255,0.15)); border-radius: 8px; padding: 9px 14px; min-height: 40px; font-size: 13px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 7px; text-align: center; transition: background 0.12s, border-color 0.12s, transform 0.08s; }
      .gd-chip:hover { background: var(--bg3, rgba(255,255,255,0.12)); border-color: var(--tx2, rgba(255,255,255,0.26)); }
      .gd-chip.on { background: var(--bg2, #252220); background: color-mix(in srgb, var(--btn-blue, #3b82f6) 22%, var(--bg2, #252220)); border-color: var(--btn-blue, #3b82f6); color: var(--tx0, #fff); box-shadow: 0 0 0 1px var(--btn-blue, #3b82f6) inset; box-shadow: 0 0 0 1px color-mix(in srgb, var(--btn-blue, #3b82f6) 45%, transparent) inset; }
      .gd-kit-card { text-align: left; background: var(--bg1, rgba(255,255,255,0.045)); border: 1px solid var(--line2, rgba(255,255,255,0.12)); border-radius: 9px; padding: 10px 12px; cursor: pointer; color: var(--tx0, #f4f0e8); display: flex; flex-direction: column; gap: 3px; transition: background 0.12s, border-color 0.12s; min-width: 0; }
      .gd-kit-card:hover { background: var(--bg3, rgba(255,255,255,0.09)); border-color: var(--tx2, rgba(255,255,255,0.22)); }
      .gd-kit-card.on { background: var(--bg2, #252220); background: color-mix(in srgb, var(--btn-blue, #3b82f6) 20%, var(--bg2, #252220)); border-color: var(--btn-blue, #3b82f6); box-shadow: 0 0 0 1px var(--btn-blue, #3b82f6) inset; box-shadow: 0 0 0 1px color-mix(in srgb, var(--btn-blue, #3b82f6) 40%, transparent) inset; }
      .gd-kit-card b { font-size: 13.5px; color: var(--tx0, #fff); }
      .gd-kit-card small { font-size: 12px; color: var(--tx2, #c2bcb2); line-height: 1.3; }
      .gd-clip-picker-row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; background: var(--bg2, #1f1d1c); background: color-mix(in srgb, var(--btn-blue, #3b82f6) 14%, var(--bg2, #1f1d1c)); border: 1px solid var(--btn-blue, #3b82f6); border: 1px solid color-mix(in srgb, var(--btn-blue, #3b82f6) 48%, var(--line2, #333)); border-radius: 9px; padding: 10px 14px; }
      .gd-clip-select { flex: 1 1 280px; min-height: 38px; padding: 6px 12px; border-radius: 7px; border: 1px solid var(--line2, rgba(255,255,255,0.22)); background: var(--bg0, #141312); color: var(--tx0, #f4f0e8); font-size: 13.5px; font-weight: 600; cursor: pointer; }
      .gd-dna-pill { background: var(--bg2, #1f1d1c); background: color-mix(in srgb, var(--btn-blue, #3b82f6) 18%, var(--bg2, #1f1d1c)); border: 1px solid var(--btn-blue, #3b82f6); border: 1px solid color-mix(in srgb, var(--btn-blue, #3b82f6) 54%, var(--line2, #333)); border-radius: 9px; padding: 9px 14px; font-size: 13px; color: var(--tx0, #dcfaf8); display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
      .gd-dna-steps { display: flex; flex-direction: column; gap: 5px; background: var(--bg0, rgba(0,0,0,0.28)); border: 1px solid var(--line2, rgba(255,255,255,0.09)); border-radius: 9px; padding: 10px 12px; }
      .gd-steps-scroll { overflow-x: auto; max-width: 100%; display: flex; flex-direction: column; gap: 5px; }
      .gd-step-row { display: grid; grid-template-columns: 64px repeat(16, minmax(16px, 1fr)); gap: 4px; align-items: center; min-width: 392px; }
      .gd-step-lbl { font-size: 12px; font-weight: 700; color: var(--tx1, #cbc5bb); }
      .gd-step-cell { height: 20px; border-radius: 4px; background: var(--bg2, rgba(255,255,255,0.06)); border: 1px solid var(--line2, rgba(255,255,255,0.08)); }
      .gd-step-cell.beat { border-color: var(--tx3, rgba(255,255,255,0.18)); }
      .gd-step-cell.hit-k { background: var(--acc, #f5a623); border-color: var(--acc, #f5a623); border-color: color-mix(in srgb, var(--acc, #f5a623) 82%, #fff); }
      .gd-step-cell.hit-s { background: var(--btn-blue, #3b82f6); border-color: var(--btn-blue, #3b82f6); border-color: color-mix(in srgb, var(--btn-blue, #3b82f6) 82%, #fff); }
      .gd-step-cell.hit-h { background: #5f9ea2; border-color: #7ec2c6; }
      .gd-styles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
      @media (max-width: 980px) { .gd-styles { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
      @media (max-width: 680px) { .gd-styles { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
      .gd-style-card { text-align: left; background: var(--bg2, rgba(255,255,255,0.04)); border: 1px solid var(--line2, rgba(255,255,255,0.11)); border-radius: 10px; padding: 12px 14px; cursor: pointer; color: var(--tx0, #f4f0e8); display: flex; flex-direction: column; gap: 5px; transition: background 0.12s, border-color 0.12s; min-width: 0; }
      .gd-style-card:hover { background: var(--bg3, rgba(255,255,255,0.085)); border-color: var(--tx2, rgba(255,255,255,0.22)); }
      .gd-style-card.on { background: var(--bg2, #252220); background: color-mix(in srgb, var(--acc, #f5a623) 20%, var(--bg2, #252220)); border-color: var(--acc, #f5a623); box-shadow: 0 0 0 1px var(--acc, #f5a623) inset; box-shadow: 0 0 0 1px color-mix(in srgb, var(--acc, #f5a623) 42%, transparent) inset; }
      .gd-style-card b { font-size: 14px; font-weight: 700; color: var(--tx0, #fff); display: flex; align-items: center; justify-content: space-between; gap: 6px; }
      .gd-style-bpm { font-size: 12px; font-weight: 600; padding: 2px 7px; border-radius: 6px; background: var(--bg3, rgba(255,255,255,0.09)); color: var(--tx1, #dfd9cf); flex-shrink: 0; }
      .gd-style-card small { font-size: 12.5px; color: var(--tx2, #c4beb4); line-height: 1.35; }
      .gd-mid { display: grid; grid-template-columns: 276px 1fr; gap: 16px; align-items: stretch; }
      @media (max-width: 1040px) { .gd-mid { grid-template-columns: 1fr; } }
      .gd-xy-wrap { display: flex; flex-direction: column; justify-content: center; gap: 8px; align-items: center; background: var(--bg2, rgba(0,0,0,0.26)); border: 1px solid var(--line2, rgba(255,255,255,0.10)); border-radius: 11px; padding: 12px; }
      .gd-xy-canvas { width: 252px; max-width: 100%; height: 200px; border-radius: 8px; cursor: crosshair; touch-action: none; display: block; }
      .gd-sliders { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px 18px; align-content: center; background: var(--bg2, rgba(255,255,255,0.03)); border: 1px solid var(--line2, rgba(255,255,255,0.09)); border-radius: 11px; padding: 16px 18px; }
      @media (max-width: 900px) { .gd-sliders { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
      @media (max-width: 560px) { .gd-sliders { grid-template-columns: 1fr; } }
      .gd-ctl { display: flex; flex-direction: column; justify-content: center; gap: 7px; background: var(--bg1, rgba(0,0,0,0.18)); border: 1px solid var(--line2, rgba(255,255,255,0.07)); border-radius: 9px; padding: 10px 12px; min-width: 0; }
      .gd-ctl-top { display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: 13.5px; color: var(--tx1, #e2dcd2); }
      .gd-ctl-top b { font-size: 13.5px; color: var(--tx0, #fff); }
      .gd-ctl input[type="range"] { width: 100%; height: 20px; accent-color: var(--acc, #f5a623); cursor: pointer; }
      .gd-seed-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
      .gd-arr-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(170px, 100%), 1fr)); gap: 9px; }
      .gd-secs { display: flex; flex-wrap: wrap; gap: 8px; align-items: stretch; }
      .gd-sec-pill { flex: 1 1 132px; display: inline-flex; align-items: center; justify-content: space-between; gap: 8px; border-radius: 8px; padding: 9px 13px; font-size: 13px; font-weight: 700; color: #fff; cursor: pointer; border: 1px solid rgba(255,255,255,0.22); box-shadow: 0 2px 6px rgba(0,0,0,0.22); }
      .gd-sec-pill button { background: rgba(0,0,0,0.24); border: 0; border-radius: 5px; color: #fff; cursor: pointer; padding: 2px 7px; font-size: 13px; font-weight: 700; }
      .gd-sec-pill button:hover { background: rgba(0,0,0,0.45); }
      .gd-roll { width: 100%; height: 104px; border-radius: 9px; background: #121110; border: 1px solid var(--line2, rgba(255,255,255,0.11)); display: block; flex-shrink: 0; }
      .gd-ftr, .gd-foot { flex: none; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; border-top: 1px solid var(--line2, rgba(255,255,255,0.11)); padding: 14px 26px 18px; background: var(--bg1, #1b1918); }
      .gd-btn { border-radius: 8px; padding: 10px 18px; min-height: 42px; font-size: 14px; font-weight: 700; cursor: pointer; border: 1px solid var(--line2, rgba(255,255,255,0.18)); background: var(--bg2, rgba(255,255,255,0.08)); color: var(--tx0, #f4f0e8); display: inline-flex; align-items: center; gap: 8px; }
      .gd-btn:hover { background: var(--bg3, rgba(255,255,255,0.14)); border-color: var(--tx2, rgba(255,255,255,0.28)); }
      .gd-btn.primary { background: var(--acc, #f5a623); border-color: var(--acc, #f5a623); color: var(--acc-ink, #140d02); padding: 10px 22px; font-size: 14.5px; }
      .gd-btn.primary:hover { background: var(--acc, #f5a623); background: color-mix(in srgb, var(--acc, #f5a623) 88%, #fff); border-color: var(--acc, #f5a623); border-color: color-mix(in srgb, var(--acc, #f5a623) 88%, #fff); }
      .gd-status { font-size: 13px; font-weight: 600; color: var(--ok, #92dca9); }
      .gd-err { font-size: 13px; font-weight: 600; color: var(--bad, #ff948b); }
    `;
    document.head.appendChild(stEl);
  }

  /* ── Client-side fallback generator so browser preview & offline audition always work ── */
  function clientFallbackSong() {
    const bpm = effectiveBpm();
    const secs = state.sections || DEFAULT_ARRANGEMENTS.full_song.sections;
    const dna = state.seed_mode !== 'none' ? state.seed_dna : null;
    const clips = [];
    const locators = [];
    let cursorBeat = 0;
    let cursorBar = 1;

    secs.forEach((sec, idx) => {
      const bars = Math.max(1, parseInt(sec.bars, 10) || 4);
      const lenBeats = bars * 4;
      const role = sec.role || 'verse';
      const eMod = role === 'chorus' ? 0.22 : (role === 'intro' || role === 'outro' ? -0.22 : (role === 'bridge' ? -0.15 : 0));
      const effE = clamp(state.energy + eMod, 0.1, 1.0);
      const effC = clamp(state.complexity + (role === 'chorus' ? 0.12 : 0), 0.05, 1.0);
      const notes = [];
      const pocketB = (state.pocket_ms / 60000) * bpm;

      for (let b = 0; b < bars; b++) {
        const o = b * 4;
        const isLast = b === bars - 1 && role !== 'outro';
        if (b === 0 && (role === 'chorus' || role === 'outro') && effE >= 0.45) {
          notes.push({ pitch: 49, start_time: o, duration: 1.2, velocity: 108 });
        }
        if (dna && Array.isArray(dna.kick_grid) && dna.kick_grid.length) {
          const loopSteps = Math.max(16, dna.total_steps || 16);
          const barBase = (b * 16) % loopSteps;
          for (let s16 = 0; s16 < 16; s16++) {
            if (isLast && state.fill_amount > 0.35 && s16 >= 8) continue;
            const sw = s16 % 2 === 1 ? state.swing * 0.135 : 0;
            const kv = dna.kick_grid[(barBase + s16) % dna.kick_grid.length] || 0;
            const sv = (dna.snare_grid && dna.snare_grid[(barBase + s16) % dna.snare_grid.length]) || 0;
            const hv = (dna.hat_grid && dna.hat_grid[(barBase + s16) % dna.hat_grid.length]) || 0;
            if (kv > 0) notes.push({ pitch: 36, start_time: +(o + s16 * 0.25 + sw).toFixed(4), duration: 0.25, velocity: clamp(Math.round(kv * (0.85 + 0.25 * effE)), 30, 127) });
            if (sv > 0) notes.push({ pitch: 38, start_time: +(o + s16 * 0.25 + pocketB + sw).toFixed(4), duration: 0.22, velocity: clamp(Math.round(sv * (0.85 + 0.25 * effE)), 28, 127) });
            if (hv > 0) {
              const isOpen = Array.isArray(dna.open_hat_steps) && dna.open_hat_steps.includes((barBase + s16) % loopSteps);
              notes.push({ pitch: isOpen ? 46 : (role === 'chorus' && effE > 0.58 ? 51 : 42), start_time: +(o + s16 * 0.25 + sw).toFixed(4), duration: isOpen ? 0.32 : 0.16, velocity: clamp(Math.round(hv), 24, 122) });
            }
          }
        } else {
          const kSteps = state.style === 'house_groove' ? [0, 4, 8, 12] : (effC > 0.55 ? [0, 6, 10, 14] : [0, 10]);
          kSteps.forEach((ks) => {
            if (isLast && state.fill_amount > 0.35 && ks >= 8) return;
            const sw = ks % 2 === 1 ? state.swing * 0.135 : 0;
            notes.push({ pitch: 36, start_time: +(o + ks * 0.25 + sw).toFixed(4), duration: 0.25, velocity: Math.round(92 + 24 * effE) });
          });
          const snSteps = state.style === 'trap_halftime' ? [8] : [4, 12];
          const snPitch = (role === 'intro' || role === 'bridge') && effE < 0.48 ? 37 : 38;
          snSteps.forEach((ss) => {
            if (isLast && state.fill_amount > 0.35 && ss >= 8) return;
            notes.push({ pitch: snPitch, start_time: +(o + ss * 0.25 + pocketB).toFixed(4), duration: 0.22, velocity: Math.round(84 + 28 * effE) });
          });
          const hatStep = effC > 0.62 ? 1 : 2;
          const topPitch = role === 'chorus' && effE > 0.58 ? 51 : 42;
          for (let hs = 0; hs < 16; hs += hatStep) {
            if (isLast && state.fill_amount > 0.35 && hs >= 8) continue;
            const sw = hs % 2 === 1 ? state.swing * 0.135 : 0;
            notes.push({ pitch: hs === 14 && effE > 0.5 ? 46 : topPitch, start_time: +(o + hs * 0.25 + sw).toFixed(4), duration: 0.18, velocity: hs % 4 === 0 ? 82 : 60 });
          }
        }
        if (isLast && state.fill_amount > 0.2) {
          [[2.0, 38, 86], [2.5, 48, 92], [3.0, 45, 98], [3.5, 41, 106], [3.5, 36, 100]].forEach(([rb, p, v]) => {
            notes.push({ pitch: p, start_time: +(o + rb).toFixed(4), duration: 0.22, velocity: v });
          });
        }
      }
      clips.push({
        index: idx,
        name: sec.name,
        role,
        start_bar: cursorBar,
        bars,
        start_beat: cursorBeat,
        length_beats: lenBeats,
        color: ROLE_COLORS[role] || '#5f8f92',
        notes,
      });
      locators.push({ id: 'gd_loc_' + (idx + 1), name: sec.name, role, bar: cursorBar, beat: cursorBeat });
      cursorBeat += lenBeats;
      cursorBar += bars;
    });
    return {
      ok: true,
      style: state.style,
      bpm,
      total_bars: cursorBar - 1,
      total_beats: cursorBeat,
      clips,
      locators,
    };
  }

  /* ── WebAudio Studio Drum Audition (with Open-Hat Choke & Toms!) ── */
  function ensureAudioCtx() {
    if (typeof window === 'undefined') return null;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    // A closed context can never play again: start a fresh one.
    if (audioCtx && audioCtx.state === 'closed') { audioCtx = null; noiseBuffer = null; }
    if (!audioCtx) {
      try { audioCtx = new AC(); } catch (_) { audioCtx = null; return null; }
    }
    // Safari parks the context as "interrupted" (phone call, lid close, another
    // app taking the output), not only "suspended": wake it from either.
    if (audioCtx.state !== 'running') {
      try {
        const p = audioCtx.resume();
        if (p && typeof p.catch === 'function') p.catch(() => {});
      } catch (_) {}
    }
    if (!noiseBuffer || noiseBuffer.sampleRate !== audioCtx.sampleRate) {
      const len = Math.floor(audioCtx.sampleRate * 1.4);
      noiseBuffer = audioCtx.createBuffer(1, len, audioCtx.sampleRate);
      const ch = noiseBuffer.getChannelData(0);
      for (let i = 0; i < len; i++) ch[i] = Math.random() * 2 - 1;
    }
    return audioCtx;
  }

  // Every start/stop of the preview bumps this, so a preview that was still
  // waiting on the server when Stop, a second click or Close arrived never plays.
  let auditionGen = 0;

  function stopAudition() {
    auditionGen++;
    auditionTimers.forEach((t) => clearTimeout(t));
    auditionTimers = [];
    activeNodes.forEach((n) => {
      try { if (n.stop) n.stop(); if (n.disconnect) n.disconnect(); } catch (_) {}
    });
    activeNodes = [];
    activeOpenHatGain = null;
    if (state.auditioning || state.auditionPending) {
      state.auditioning = false;
      state.auditionPending = false;
      renderModal();
    }
  }

  function scheduleStudioHit(ctx, dest, pitch, when, vel) {
    // A pushed-early (humanized) first hit can land before "now"; Web Audio
    // rejects negative times outright, so never schedule in the past.
    when = Math.max(ctx.currentTime || 0, Number.isFinite(+when) ? +when : 0);
    const v = clamp((Number.isFinite(+vel) && +vel > 0 ? +vel : 96) / 127, 0.12, 1.0);
    if (pitch === 35 || pitch === 36) {
      const osc = ctx.createOscillator(), g = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(152 * (0.85 + 0.25 * v), when);
      osc.frequency.exponentialRampToValueAtTime(48, when + 0.13);
      g.gain.setValueAtTime(0.45 * v, when);
      g.gain.exponentialRampToValueAtTime(0.0008, when + 0.26);
      osc.connect(g); g.connect(dest);
      osc.start(when); osc.stop(when + 0.28);
      activeNodes.push(osc, g);
      return;
    }
    if (pitch === 37) {
      const osc = ctx.createOscillator(), g = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(860, when);
      g.gain.setValueAtTime(0.26 * v, when);
      g.gain.exponentialRampToValueAtTime(0.0008, when + 0.045);
      osc.connect(g); g.connect(dest);
      osc.start(when); osc.stop(when + 0.055);
      activeNodes.push(osc, g);
      return;
    }
    if (pitch === 38 || pitch === 39 || pitch === 40) {
      const osc = ctx.createOscillator(), og = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(188, when);
      osc.frequency.exponentialRampToValueAtTime(118, when + 0.07);
      og.gain.setValueAtTime(0.25 * v, when);
      og.gain.exponentialRampToValueAtTime(0.0008, when + 0.12);
      osc.connect(og); og.connect(dest);
      osc.start(when); osc.stop(when + 0.13);

      const src = ctx.createBufferSource(), flt = ctx.createBiquadFilter(), ng = ctx.createGain();
      src.buffer = noiseBuffer;
      flt.type = pitch === 39 ? 'bandpass' : 'highpass';
      flt.frequency.setValueAtTime(pitch === 39 ? 1450 : 1350, when);
      ng.gain.setValueAtTime(0.30 * (v * v + 0.15), when);
      ng.gain.exponentialRampToValueAtTime(0.0008, when + 0.18);
      src.connect(flt); flt.connect(ng); ng.connect(dest);
      src.start(when); src.stop(when + 0.20);
      activeNodes.push(osc, og, src, flt, ng);
      return;
    }
    if (pitch === 41 || pitch === 43 || pitch === 45 || pitch === 47 || pitch === 48 || pitch === 50) {
      const osc = ctx.createOscillator(), g = ctx.createGain();
      const baseF = pitch <= 43 ? 88 : (pitch <= 47 ? 124 : 164);
      osc.type = 'sine';
      osc.frequency.setValueAtTime(baseF * 1.55, when);
      osc.frequency.exponentialRampToValueAtTime(baseF, when + 0.06);
      g.gain.setValueAtTime(0.36 * v, when);
      g.gain.exponentialRampToValueAtTime(0.0008, when + 0.24);
      osc.connect(g); g.connect(dest);
      osc.start(when); osc.stop(when + 0.26);
      activeNodes.push(osc, g);
      return;
    }
    if ((pitch === 42 || pitch === 44) && activeOpenHatGain) {
      try { activeOpenHatGain.gain.setTargetAtTime(0.0001, when, 0.008); } catch (_) {}
      activeOpenHatGain = null;
    }
    const dur = pitch === 49 ? 0.95 : (pitch === 51 ? 0.55 : (pitch === 46 ? 0.34 : 0.055));
    const src = ctx.createBufferSource(), flt = ctx.createBiquadFilter(), g = ctx.createGain();
    src.buffer = noiseBuffer;
    flt.type = 'highpass';
    flt.frequency.setValueAtTime(pitch === 49 ? 3800 : (pitch === 51 ? 5200 : 7200), when);
    g.gain.setValueAtTime((pitch === 49 ? 0.26 : 0.19) * v, when);
    g.gain.exponentialRampToValueAtTime(0.0008, when + dur);
    src.connect(flt); flt.connect(g); g.connect(dest);
    src.start(when); src.stop(when + dur + 0.03);
    if (pitch === 46) activeOpenHatGain = g;
    activeNodes.push(src, flt, g);
  }

  async function previewGrooveAndTurnaround() {
    if (state.auditioning || state.auditionPending) {
      stopAudition();
      return;
    }
    const ctx = ensureAudioCtx();
    if (!ctx) return;
    const gen = ++auditionGen;
    state.auditionPending = true;
    renderModal();

    let song = null;
    try {
      const res = await fetch('/api/daw/groove_drummer/generate', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          style: state.style,
          bpm: effectiveBpm(),
          sections: [
            { name: 'Preview Groove', role: 'verse', bars: 4 },
            { name: 'Chorus Hit', role: 'chorus', bars: 1 },
          ],
          complexity: state.complexity,
          energy: state.energy,
          swing: state.swing,
          pocket_ms: state.pocket_ms,
          humanize: state.humanize,
          fill_amount: Math.max(0.5, state.fill_amount),
          seed: state.seed,
          seed_mode: state.seed_mode,
          seed_dna: state.seed_mode !== 'none' ? state.seed_dna : null,
          variation: state.variation,
          kit_mode: 'current_kit',
          apply_to_engine: false,
        }),
      });
      const d = await res.json().catch(() => null);
      if (d && d.ok && d.song) song = d.song;
    } catch (_) {}
    // Stopped, restarted or closed while the pattern was loading: stay silent.
    if (gen !== auditionGen || !state.open) return;
    state.auditionPending = false;
    if (!song) song = clientFallbackSong();
    state.previewSong = song;

    const master = ctx.createGain();
    master.gain.value = 0.85;
    master.connect(ctx.destination);
    activeNodes.push(master);

    const songBpm = Number(song.bpm);
    const spb = 60 / (Number.isFinite(songBpm) && songBpm > 0 ? songBpm : effectiveBpm());
    const t0 = ctx.currentTime + 0.05;
    const maxPreviewBeats = 17.0;
    (song.clips || []).forEach((clip) => {
      const cOff = Number(clip.start_beat) || 0;
      if (cOff >= maxPreviewBeats) return;
      (clip.notes || []).forEach((n) => {
        const beat = cOff + (Number(n.start_time) || 0);
        if (beat <= maxPreviewBeats) {
          // One bad note must not cut the rest of the preview short.
          try { scheduleStudioHit(ctx, master, n.pitch, t0 + beat * spb, n.velocity); } catch (_) {}
        }
      });
    });

    state.auditioning = true;
    renderModal();
    auditionTimers.push(setTimeout(() => stopAudition(), Math.round((maxPreviewBeats * spb + 0.4) * 1000)));
  }

  /* ── Session Clip Discovery, Auto-Selection & Client/Server Groove DNA Extraction ── */
  function isMidiClipObj(clip, track) {
    if (!clip) return false;
    if (clip.kind === 'midi' || clip.type === 'midi') return true;
    if (clip.kind === 'audio' || clip.type === 'audio') return false;
    if (Array.isArray(clip.notes)) return true;
    return Boolean(track && (track.kind === 'midi' || track.type === 'midi'));
  }

  function makeSourceKey(trackId, clipId) {
    return String(trackId || '') + '::' + String(clipId || '');
  }

  function listSessionClips(wantKind) {
    const HX = window.HX;
    if (!HX || !HX.S || !HX.S.session) return [];
    const S = HX.S;
    const tracks = S.session.tracks || [];
    const out = [];
    const seen = new Set();

    tracks.forEach((t, ti) => {
      if (!t || t.isMaster || t.kind === 'bus' || t.type === 'bus') return;
      const pushCandidate = (c, fromSlot) => {
        if (!c || c.id == null) return;
        const midi = isMidiClipObj(c, t);
        if (wantKind === 'midi' && !midi) return;
        if (wantKind === 'audio' && midi) return;
        const key = makeSourceKey(t.id, c.id);
        if (seen.has(key)) return;
        seen.add(key);
        const startBeat = Number.isFinite(+c.start) ? +c.start : 0;
        const lenBeats = Number.isFinite(+c.len) && +c.len > 0 ? +c.len : 4;
        const barAt = (b) => (HX.barOf ? HX.barOf(b) : b / 4 + 1);
        const barNum = Math.floor(barAt(startBeat));
        const barsLen = Math.max(1, Math.round((barAt(startBeat + lenBeats) - barAt(startBeat)) * 10) / 10);
        const locLabel = fromSlot ? 'Session Slot' : `Bar ${barNum} · ${barsLen}b`;
        out.push({
          key,
          track: t,
          clip: c,
          kind: midi ? 'midi' : 'audio',
          label: `${t.name || ('Track ' + (ti + 1))} — ${c.name || (midi ? 'MIDI Clip' : 'Audio Clip')} (${locLabel})`,
        });
      };
      (t.clips || []).forEach((c) => pushCandidate(c, false));
      (t.slots || []).forEach((c) => pushCandidate(c, true));
      if (Array.isArray(S.scenes)) {
        S.scenes.forEach((sc) => {
          const sl = sc && sc.slots && sc.slots[ti];
          if (sl) pushCandidate(sl, true);
        });
      }
    });
    return out;
  }

  async function ensureLiveRegionsLoaded() {
    const HX = window.HX;
    if (!HX || !HX.mcp || !HX.mcp.connected || !HX.S || !HX.S.session) return;
    const tracks = HX.S.session.tracks || [];
    const anyEmpty = tracks.some((t) => t && !t.isMaster && (!t.clips || !t.clips.length));
    if (anyEmpty && typeof HX.refreshRegions === 'function') {
      try { await HX.refreshRegions(); } catch (_) {}
    }
  }

  function findBestStudioClip(preferKind) {
    const HX = window.HX;
    if (!HX || !HX.S || !HX.S.session) return null;
    const S = HX.S;
    const ui = S.ui || {};
    const candidates = listSessionClips(preferKind);
    if (!candidates.length) {
      if (!preferKind) {
        const anyAll = listSessionClips('midi').concat(listSessionClips('audio'));
        return anyAll[0] || null;
      }
      return null;
    }

    // 0) Explicit dropdown choice if valid for this kind
    if (state.selected_source_key) {
      const byKey = candidates.find((e) => e.key === state.selected_source_key);
      if (byKey) return byKey;
    }

    // 1) Explicitly selected clip / region ID
    const selCid = ui.selectedClipId || ui.selectedRegionId || ui.clipId || ui.regionId || (HX.selectedClipIds && HX.selectedClipIds()[0]);
    if (selCid != null && selCid !== '') {
      const hitClip = candidates.find((e) => String(e.clip.id) === String(selCid));
      if (hitClip) return hitClip;
    }

    // 2) Clip / region on currently selected track
    const selTid = ui.selectedTrackId || ui.trackId;
    if (selTid != null && selTid !== '') {
      const hitTrack = candidates.find((e) => String(e.track.id) === String(selTid));
      if (hitTrack) return hitTrack;
    }

    // 3) First matching audio/MIDI track with clips/regions in S.session.tracks
    return candidates[0];
  }

  function classifyMidiPitchRole(pitch) {
    const p = Math.round(Number(pitch) || 36);
    if (p === 35 || p === 36) return 'kick';
    if (p === 37 || p === 38 || p === 39 || p === 40) return 'snare';
    if (p === 46) return 'open_hat';
    if (p === 42 || p === 44 || p === 49 || p === 51 || p === 52 || p === 55 || p === 57 || p === 59) return 'hat';
    if (p === 41 || p === 43 || p === 45 || p === 47 || p === 48 || p === 50) return 'tom';
    // Melodic MIDI clips: map bass notes to kick rhythm, mid notes to snare, upper notes to hats
    if (p < 52) return 'kick';
    if (p < 64) return 'snare';
    return 'hat';
  }

  function buildClientDnaFromEvents(events, loopBars, bpm, sourceKind, name) {
    const bars = clamp(Math.round(loopBars || 1), 1, 4);
    const totalSteps = bars * 16;
    const kickGrid = new Array(totalSteps).fill(0);
    const snareGrid = new Array(totalSteps).fill(0);
    const hatGrid = new Array(totalSteps).fill(0);
    const openHatSteps = [];
    const oddOffsets = [];

    (events || []).forEach((ev) => {
      const beat = Math.max(0, Number(ev.beat) || 0);
      const vel = clamp(Math.round(Number(ev.vel) || 92), 1, 127);
      const rawStep = beat * 4;
      const stepIdx = ((Math.round(rawStep) % totalSteps) + totalSteps) % totalSteps;
      const step16 = stepIdx % 16;
      const offsetBeats = (beat - Math.floor(rawStep) * 0.25);
      if (step16 % 2 === 1 && offsetBeats >= 0 && offsetBeats <= 0.11) oddOffsets.push(offsetBeats);
      if (ev.role === 'kick') kickGrid[stepIdx] = Math.max(kickGrid[stepIdx], vel);
      else if (ev.role === 'snare') snareGrid[stepIdx] = Math.max(snareGrid[stepIdx], vel);
      else if (ev.role === 'open_hat') {
        hatGrid[stepIdx] = Math.max(hatGrid[stepIdx], vel);
        if (!openHatSteps.includes(stepIdx)) openHatSteps.push(stepIdx);
      } else {
        hatGrid[stepIdx] = Math.max(hatGrid[stepIdx], vel);
      }
    });

    if (!kickGrid.some((v) => v > 0) && !snareGrid.some((v) => v > 0) && !hatGrid.some((v) => v > 0)) {
      kickGrid[0] = 104;
      if (totalSteps >= 16) { snareGrid[4] = 98; snareGrid[12] = 102; }
    }

    const measuredSwing = oddOffsets.length
      ? clamp((oddOffsets.reduce((a, b) => a + b, 0) / oddOffsets.length) / 0.135, 0, 0.65)
      : state.swing;
    const kickHits = kickGrid.filter((v) => v > 0).length;
    const snareHits = snareGrid.filter((v) => v > 0).length;
    const hatHits = hatGrid.filter((v) => v > 0).length;
    const swingPct = Math.round(50 + measuredSwing * 38);
    const cleanName = String(name || 'Selected Clip');

    return {
      name: cleanName,
      source_kind: sourceKind,
      detected_bpm: Math.round(bpm * 100) / 100,
      loop_bars: bars,
      total_steps: totalSteps,
      kick_grid: kickGrid,
      snare_grid: snareGrid,
      hat_grid: hatGrid,
      open_hat_steps: openHatSteps.sort((a, b) => a - b),
      tom_steps: {},
      perc_steps: {},
      swing: +measuredSwing.toFixed(4),
      pocket_ms: state.pocket_ms,
      timing_offsets: new Array(16).fill(0),
      kick_hits: kickHits,
      snare_hits: snareHits,
      hat_hits: hatHits,
      summary: `Seeded from '${cleanName}' (${sourceKind.toUpperCase()}, ${bars}b @ ${Math.round(bpm)} BPM) · ${kickHits + snareHits} kick/snare hits · ${hatHits} hats · ${swingPct}% swing`,
    };
  }

  function analyzeAudioPeaksClientSide(clip, track) {
    const bpm = effectiveBpm();
    const lenBeats = Math.max(4, clipBeats(clip));
    const loopBars = lenBeats >= 8 ? 2 : 1;
    const totalSteps = loopBars * 16;
    const peaks = clip && clip.peaks && clip.peaks.length ? clip.peaks : null;
    const events = [];

    if (peaks && peaks.length >= 16) {
      const pres = Number(clip.pres) || (window.HX && window.HX.PEAK_RES) || (peaks.length / lenBeats);
      const samplesPerStep = Math.max(1, (pres * 0.25));
      let maxPk = 0;
      const stepEnergy = [];
      for (let s = 0; s < totalSteps; s++) {
        const i0 = Math.floor(s * samplesPerStep);
        const i1 = Math.min(peaks.length, Math.max(i0 + 1, Math.floor((s + 0.65) * samplesPerStep)));
        let pk = 0;
        for (let i = i0; i < i1; i++) {
          const v = Math.abs(peaks[i] || 0);
          if (v > pk) pk = v;
        }
        stepEnergy.push(pk);
        if (pk > maxPk) maxPk = pk;
      }
      const norm = maxPk > 1e-4 ? maxPk : 1;
      stepEnergy.forEach((e, idx) => {
        const rel = e / norm;
        const s16 = idx % 16;
        const beat = idx * 0.25;
        const vel = clamp(Math.round(42 + rel * 82), 36, 124);
        if (s16 === 4 || s16 === 12) {
          if (rel >= 0.26) events.push({ role: 'snare', beat, vel });
        } else if (s16 === 0 || s16 === 8 || rel >= 0.58) {
          if (rel >= 0.28) events.push({ role: 'kick', beat, vel });
        }
        if (rel >= 0.18) {
          events.push({ role: s16 === 14 && rel >= 0.45 ? 'open_hat' : 'hat', beat, vel: clamp(Math.round(vel * 0.78), 28, 110) });
        }
      });
    } else {
      [0, 10].forEach((s) => events.push({ role: 'kick', beat: s * 0.25, vel: 108 }));
      [4, 12].forEach((s) => events.push({ role: 'snare', beat: s * 0.25, vel: 102 }));
      for (let s = 0; s < 16; s += 2) events.push({ role: s === 14 ? 'open_hat' : 'hat', beat: s * 0.25, vel: 78 });
    }
    return buildClientDnaFromEvents(events, loopBars, bpm, 'audio', (clip && clip.name) || (track && track.name) || 'Audio Clip');
  }

  async function resolveClipDiskCandidates(clip) {
    const cands = [];
    const push = (p) => {
      const s = String(p || '').trim();
      if (s && !cands.includes(s)) cands.push(s);
    };
    push(clip.path);
    push(clip.file);
    push(clip.sourcePath);

    const HX = window.HX;
    let srcFile = String(clip.source || '').trim();
    if (clip.real && HX && HX.mcp && HX.mcp.connected) {
      try {
        const info = await HX.mcp.call('region_get_info', { regionId: String(clip.id) }, { quiet: true });
        if (info) {
          push(info.sourcePath);
          push(info.filePath);
          if (info.audio) {
            push(info.audio.filePath);
            push(info.audio.sourcePath);
            if (!srcFile) srcFile = String(info.audio.fileName || info.audio.sourceName || '').trim();
          }
          if (!srcFile && info.sourceName) srcFile = String(info.sourceName).trim();
        }
      } catch (_) {}
    }

    const folder = HX && HX.songParts ? HX.songParts.folder() : '';
    const sessName = String((HX && HX.S && HX.S.session && HX.S.session.name) || '').replace(/\.ardour$/i, '').trim();
    if (folder && srcFile) {
      const sep = folder.includes('\\') ? '\\' : '/';
      const base = srcFile.split(/[\\/]/).pop();
      if (sessName) push(`${folder}${sep}interchange${sep}${sessName}${sep}audiofiles${sep}${base}`);
      push(`${folder}${sep}audiofiles${sep}${base}`);
      push(`${folder}${sep}Samples${sep}${base}`);
      push(`${folder}${sep}${base}`);
    }
    return cands;
  }

  async function analyzeStudioClipEntry(entry, preferKind) {
    if (!entry || !entry.clip) return;
    const HX = window.HX;
    const { track, clip } = entry;
    const isMidi = entry.kind === 'midi' || preferKind === 'midi';

    state.selected_source_key = entry.key;
    state.seed_mode = isMidi ? 'midi_clip' : 'audio_clip';
    state.errorMsg = '';
    state.busy = true;
    state.previewSong = null;
    if (HX && typeof HX.select === 'function' && track && track.id != null) {
      try { HX.select(track.id, clip.id); } catch (_) {}
    }
    renderModal();

    try {
      if (isMidi) {
        if (clip.real && (!clip.notes || !clip.notes.length) && HX && HX.mcp && HX.mcp.connected) {
          if (typeof HX.loadClipNotes === 'function') {
            try { await HX.loadClipNotes(clip); } catch (_) {}
          }
          if ((!clip.notes || !clip.notes.length) && HX.mcp.call) {
            try {
              const r = await HX.mcp.call('midi_note_list', { regionId: String(clip.id) }, { quiet: true });
              if (r && typeof HX.notesFromEngine === 'function') {
                clip.notes = HX.notesFromEngine(r, clipBeats(clip));
              }
            } catch (_) {}
          }
        }
        const rawNotes = Array.isArray(clip.notes) ? clip.notes : [];
        const notesPayload = rawNotes.map((n) => ({
          pitch: n.pitch != null ? n.pitch : (n.note != null ? n.note : 36),
          start_time: n.t != null ? n.t : (n.start != null ? n.start : (n.start_time || 0)),
          duration: n.len != null ? n.len : (n.dur != null ? n.dur : (n.duration || 0.25)),
          velocity: n.vel != null ? n.vel : (n.velocity || 96),
        }));

        let dna = null;
        if (notesPayload.length) {
          try {
            const res = await fetch('/api/daw/groove_drummer/analyze_seed', {
              method: 'POST',
              headers: authHeaders({ 'Content-Type': 'application/json' }),
              body: JSON.stringify({
                midi_notes: notesPayload,
                length_beats: clipBeats(clip),
                bpm: effectiveBpm(),
                name: clip.name || track.name || 'MIDI Clip',
              }),
            });
            const d = await res.json().catch(() => null);
            if (d && d.ok && d.seed_dna) dna = d.seed_dna;
          } catch (_) {}
        }
        if (!dna) {
          const evs = notesPayload.map((n) => ({
            role: classifyMidiPitchRole(n.pitch),
            beat: n.start_time,
            vel: n.velocity,
          }));
          dna = buildClientDnaFromEvents(evs, Math.max(1, Math.round(clipBeats(clip) / 4)), effectiveBpm(), 'midi', clip.name || track.name || 'MIDI Clip');
        }
        state.seed_dna = dna;
        state.seed_mode = 'midi_clip';
        state.seed_audio_path = '';
        state.sliced_kit = null;
        state.seed_name = clip.name || track.name || 'MIDI Clip';
        if (state.kit_mode === 'sliced_from_audio') state.kit_mode = 'new_kit';
        state.statusMsg = dna.summary;
      } else {
        /* the file that holds what this clip plays: a cut clip is a part of a recording, a stereo one is kept as two files */
        let own = '';
        if (HX && HX.api && HX.api.inApp && HX.stemSeparate && HX.stemSeparate.clipFile) {
          try {
            const f = await HX.stemSeparate.clipFile(clip);
            if (f.path && f.offsetS != null) own = f.path;
          } catch (_) {}
        }
        const candidates = own ? [own] : await resolveClipDiskCandidates(clip);
        const sr = (HX && HX.S && HX.S.session && Number(HX.S.session.sampleRate)) || 48000;
        const startSec = !own && Number.isFinite(+clip.offS) && +clip.offS > 0 ? +(+clip.offS / sr).toFixed(4) : null;
        const endSec = !own && Number.isFinite(+clip.lenS) && +clip.lenS > 0
          ? +(((Number(clip.offS) || 0) + +clip.lenS) / sr).toFixed(4)
          : null;

        let loadedFromDisk = false;
        for (const fp of candidates) {
          try {
            const wantSlice = state.kit_mode === 'sliced_from_audio';
            const res = await fetch('/api/daw/groove_drummer/analyze_seed', {
              method: 'POST',
              headers: authHeaders({ 'Content-Type': 'application/json' }),
              body: JSON.stringify({
                audio_path: fp,
                bpm: synced() ? effectiveBpm() : null,
                start_sec: startSec,
                end_sec: endSec,
                name: clip.name || track.name || fp.split(/[\\/]/).pop(),
                slice_kit: wantSlice,
                kit_preset: state.kit_preset,
              }),
            });
            const d = await res.json().catch(() => null);
            if (d && d.ok && d.seed_dna) {
              state.seed_dna = d.seed_dna;
              state.sliced_kit = d.sliced_kit || null;
              state.seed_mode = 'audio_clip';
              state.seed_audio_path = fp;
              state.seed_name = clip.name || track.name || d.seed_dna.name;
              state.statusMsg = d.seed_dna.summary + (d.sliced_kit ? ` · Sliced ${d.sliced_kit.sliced_roles.length} drum hits` : '');
              loadedFromDisk = true;
              break;
            }
          } catch (_) {}
        }

        if (!loadedFromDisk) {
          if (clip.real && (!clip.peaks || !clip.peaks.some((v) => Math.abs(v) > 1e-4)) && HX && HX.mcp && HX.mcp.connected && HX.mcp.call) {
            try {
              const totalS = Math.max(1024, Number(clip.lenS) || 48000 * 4);
              const spp = Math.max(64, Math.floor(totalS / 512));
              const pkRes = await HX.mcp.call('region_get_peaks', { region_id: String(clip.id), samples_per_pixel: spp, start_samples: 0, length_samples: totalS }, { quiet: true });
              const ch0 = pkRes && pkRes.channels && pkRes.channels[0] && pkRes.channels[0].peaks;
              if (Array.isArray(ch0) && ch0.length) {
                clip.peaks = Float32Array.from(ch0.map((p) => Math.max(Math.abs(p[0] || 0), Math.abs(p[1] || 0))));
                clip.pres = ch0.length / Math.max(1, Number(clip.len) || 4);
              }
            } catch (_) {}
          }
          const fallbackDna = analyzeAudioPeaksClientSide(clip, track);
          state.seed_dna = fallbackDna;
          state.sliced_kit = null;
          state.seed_mode = 'audio_clip';
          state.seed_audio_path = '';
          state.seed_name = clip.name || track.name || 'Audio Clip';
          state.statusMsg = fallbackDna.summary;
        }
      }
    } catch (e) {
      state.errorMsg = e.message || String(e);
    } finally {
      state.busy = false;
      renderModal();
    }
  }

  async function captureSelectedStudioClip(preferKind) {
    const targetKind = preferKind === 'midi' ? 'midi' : (preferKind === 'audio' ? 'audio' : null);
    if (targetKind) {
      state.seed_mode = targetKind === 'midi' ? 'midi_clip' : 'audio_clip';
      if (targetKind === 'midi' && state.kit_mode === 'sliced_from_audio') state.kit_mode = 'new_kit';
      state.errorMsg = '';
      renderModal();
    }
    await ensureLiveRegionsLoaded();
    const found = findBestStudioClip(targetKind);
    if (!found) {
      const kindWord = targetKind === 'midi' ? 'MIDI' : (targetKind === 'audio' ? 'Audio' : 'MIDI or Audio');
      state.seed_dna = null;
      state.statusMsg = '';
      state.errorMsg = `No ${kindWord} clips in this session yet — add/record one on a track or click Pick Audio / MIDI File….`;
      renderModal();
      return;
    }
    await analyzeStudioClipEntry(found, found.kind);
  }

  async function analyzeSeedFile(filePath, displayName) {
    state.busy = true;
    state.errorMsg = '';
    renderModal();
    try {
      const isMidiFile = /\.(mid|midi)$/i.test(filePath);
      const wantSlice = !isMidiFile && state.kit_mode === 'sliced_from_audio';
      const res = await fetch('/api/daw/groove_drummer/analyze_seed', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({
          audio_path: filePath,
          bpm: synced() ? effectiveBpm() : null,
          name: displayName || filePath.split(/[\\/]/).pop(),
          slice_kit: wantSlice,
          kit_preset: state.kit_preset,
        }),
      });
      const d = await res.json();
      if (!d.ok) throw new Error(d.error || 'Could not analyze seed file');
      state.seed_dna = d.seed_dna;
      state.sliced_kit = d.sliced_kit || null;
      state.seed_mode = isMidiFile ? 'midi_clip' : 'audio_clip';
      state.seed_audio_path = isMidiFile ? '' : filePath;
      state.seed_name = displayName || d.seed_dna.name;
      state.statusMsg = d.seed_dna.summary + (d.sliced_kit ? ` · Sliced ${d.sliced_kit.sliced_roles.length} drum hits` : '');
    } catch (e) {
      state.errorMsg = e.message || String(e);
    } finally {
      state.busy = false;
      renderModal();
    }
  }

  async function pickSeedFile() {
    const HX = window.HX;
    if (HX && typeof HX.pickPath === 'function') {
      const picked = await HX.pickPath('audio');
      if (picked) await analyzeSeedFile(picked);
      return;
    }
    state.errorMsg = 'File picker requires the HypnoDAW server.';
    renderModal();
  }

  /* ── 1-Click Generate Full Drum Track & Sections ── */
  function applySongToBrowserSession(song, kitInfo) {
    const HX = window.HX;
    if (!HX || !HX.S || !HX.S.session) return;
    const S = HX.S;
    const session = S.session;
    const tracks = session.tracks || (session.tracks = []);
    const prevLocators = Array.isArray(session.locators) ? session.locators.slice() : [];
    const prevTempo = session.tempo;
    const prevLen = session.lengthBeats;

    const kitLabel = (kitInfo && kitInfo.label) || 'Studio Drum Kit';
    const ts = Date.now();

    let reuseTrack = null;
    let prevClipsOnReuse = null;
    if (state.kit_mode === 'current_kit' && S.ui && S.ui.trackId) {
      const cand = tracks.find((t) => t && t.id === S.ui.trackId && (t.kind === 'midi' || t.type === 'midi'));
      if (cand) {
        reuseTrack = cand;
        prevClipsOnReuse = (cand.clips || []).slice();
      }
    }

    const builtClips = (song.clips || []).map((c, idx) => {
      const cid = `gd_clip_${ts}_${idx}`;
      const mappedNotes = (c.notes || []).map((n, ni) => ({
        noteId: `${cid}_n${ni}`,
        id: `${cid}_n${ni}`,
        pitch: n.pitch,
        t: n.start_time,
        len: n.duration,
        vel: n.velocity,
        start: n.start_time,
        dur: n.duration,
        velocity: n.velocity,
        channel: 1,
      }));
      return {
        id: cid,
        name: c.name,
        kind: 'midi',
        role: c.role,
        start: c.start_beat,
        len: c.length_beats,
        gainDb: 0,
        color: c.color || ROLE_COLORS[c.role] || '#d4845a',
        notes: mappedNotes,
      };
    });

    const newTrack = reuseTrack || {
      id: `gd_trk_${ts}`,
      name: `Groove Drummer · ${kitLabel}`,
      kind: 'midi',
      type: 'midi',
      role: 'drums',
      drumRack: true,
      color: '#d4845a',
      faderDb: -3.5,
      pan: 0,
      mute: false,
      solo: false,
      arm: false,
      height: 68,
      meter: { l: -60, r: -60, pk: -60, clip: false },
      sends: (session.returns || []).map((r, ri) => ({ index: ri, name: r.name, db: ri === 0 ? -18 : -24 })),
      devices: [
        {
          name: `sfizz · ${kitLabel}`,
          kind: 'drum_rack',
          cat: 'Drums',
          on: true,
          sfzPath: (kitInfo && kitInfo.sfz_path) || '',
          params: [
            { n: 'Punch', v: 46, min: 0, max: 100, unit: '%', d: 46 },
            { n: 'Room',  v: 20, min: 0, max: 100, unit: '%', d: 20 },
            { n: 'Drive', v: 14, min: 0, max: 100, unit: '%', d: 14 },
          ],
        },
      ],
      clips: builtClips,
      slots: builtClips.map((c, si) => Object.assign({}, c, { id: `${c.id}_s${si}` })),
    };

    const newLocators = (song.locators || []).map((l, li) => ({
      id: `gd_loc_${ts}_${li}`,
      name: l.name,
      beat: l.beat,
    }));

    const refreshUI = () => {
      if (HX.select) HX.select(newTrack.id, builtClips[0] ? builtClips[0].id : null);
      if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
      if (HX.mountMixer) HX.mountMixer();
      if (HX.mountSession) HX.mountSession();
      mountTriggers();
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.emit) {
        HX.emit('locators');
        HX.emit('session-light');
        HX.emit('select');
      }
    };

    const doApply = () => {
      if (reuseTrack) reuseTrack.clips = builtClips.slice();
      else if (!tracks.includes(newTrack)) tracks.push(newTrack);
      session.locators = prevLocators
        .filter((pl) => !newLocators.some((nl) => Math.abs(nl.beat - pl.beat) < 0.01))
        .concat(newLocators)
        .sort((a, b) => a.beat - b.beat);
      if (!synced() && song.bpm) {
        session.tempo = song.bpm;
        session._userSetTempo = true;
        const tEl = HX.$ && HX.$('#tempo');
        if (tEl) tEl.textContent = Number(song.bpm).toFixed(2);
      }
      if (!session.lengthBeats || session.lengthBeats < song.total_beats + 16) {
        session.lengthBeats = song.total_beats + 16;
      }
      refreshUI();
    };

    const doUndo = () => {
      if (reuseTrack) reuseTrack.clips = prevClipsOnReuse || [];
      else {
        const idx = tracks.indexOf(newTrack);
        if (idx >= 0) tracks.splice(idx, 1);
      }
      session.locators = prevLocators.slice();
      session.tempo = prevTempo;
      session.lengthBeats = prevLen;
      const tEl = HX.$ && HX.$('#tempo');
      if (tEl && Number.isFinite(prevTempo)) tEl.textContent = Number(prevTempo).toFixed(2);
      refreshUI();
    };

    doApply();
    if (Array.isArray(S.history)) {
      S.history.push({ label: `Groove Drummer (${song.total_bars} bars)`, undo: doUndo, redo: doApply });
      S.future = [];
      if (HX.syncUndoRedo) HX.syncUndoRedo();
      if (HX.emit) HX.emit('history');
    }
    if (HX.setView) HX.setView('arrange');
    if (HX.toast) {
      HX.toast(`Generated ${builtClips.length} drum sections (${song.total_bars} bars · ${kitLabel})`, 3600);
    }
  }

  async function generateArrangement() {
    stopAudition();
    state.busy = true;
    state.errorMsg = '';
    renderModal();

    const HX = window.HX;
    const engineLive = Boolean(HX && HX.mcp && HX.mcp.connected);
    const targetTid = (HX && HX.S && HX.S.ui && HX.S.ui.trackId) || '';

    try {
      let song = null;
      let kitInfo = null;
      let engineApplied = false, tempoSet = false, inJob = false;

      try {
        const ask = JSON.stringify({
          style: state.style,
          bpm: effectiveBpm(),
          arrangement: state.arrangement,
          sections: state.sections,
          complexity: state.complexity,
          energy: state.energy,
          swing: state.swing,
          pocket_ms: state.pocket_ms,
          humanize: state.humanize,
          fill_amount: state.fill_amount,
          seed: state.seed,
          seed_mode: state.seed_mode,
          seed_dna: state.seed_mode !== 'none' ? state.seed_dna : null,
          audio_path: state.seed_mode === 'audio_clip' ? state.seed_audio_path : '',
          seed_name: state.seed_name,
          variation: state.variation,
          kit_mode: state.kit_mode,
          kit_preset: state.kit_preset,
          target_track_id: targetTid,
          apply_to_engine: engineLive,
          sync_tempo: !synced(),
        });
        const write = async () => {
          const res = await fetch('/api/daw/groove_drummer/generate', {
            method: 'POST',
            headers: authHeaders({ 'Content-Type': 'application/json' }),
            body: ask,
          });
          const got = await res.json();
          if (!got.ok) throw new Error(got.error || 'Generation failed');
          return got;
        };
        /* the app writes the track, its clips, the section markers and the tempo: all of it is one Undo */
        inJob = Boolean(engineLive && HX.engineJob && HX.engineJob.around);
        const d = inJob
          ? await HX.engineJob.around('Groove Drummer', write, { done: (got) => Boolean(got.engine && got.engine.applied) })
          : await write();
        song = d.song;
        kitInfo = d.kit;
        engineApplied = Boolean(d.engine && d.engine.applied);
        tempoSet = Boolean(d.engine && d.engine.tempo_set);
      } catch (netErr) {
        if (engineLive) throw netErr;
        song = clientFallbackSong();
        kitInfo = { label: (DEFAULT_KIT_PRESETS.find((k) => k.id === state.kit_preset) || DEFAULT_KIT_PRESETS[0]).label };
      }

      state.previewSong = song;
      if (engineApplied && HX && typeof HX.loadFromEngine === 'function') {
        /* the song's tempo is the session's now: a file dropped later never replaces it */
        if (tempoSet && HX.S && HX.S.session) HX.S.session._userSetTempo = true;
        if (!inJob) await (HX.reloadKeepingHistory || HX.loadFromEngine)();
        if (tempoSet && HX.S && HX.S.session) HX.S.session._userSetTempo = true;
        if (HX.setView) HX.setView('arrange');
        if (HX.toast) HX.toast(`Groove Drummer added ${song.clips.length} sections (${song.total_bars} bars) to session!`, 3800);
      } else {
        applySongToBrowserSession(song, kitInfo);
      }
      closeModal();
    } catch (e) {
      state.errorMsg = e.message || String(e);
    } finally {
      state.busy = false;
      renderModal();
    }
  }

  /* ── Canvas Painters: 2D X-Y Pad & Full-Width Section Roll ── */
  function paintXYPad(canvas) {
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
    const w = Math.max(160, Math.round(canvas.clientWidth || 252));
    const h = Math.max(140, Math.round(canvas.clientHeight || 200));
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    if (typeof ctx.setTransform === 'function') ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#131211';
    ctx.fillRect(0, 0, w, h);

    ctx.strokeStyle = 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(w / 2, 10); ctx.lineTo(w / 2, h - 10);
    ctx.moveTo(10, h / 2); ctx.lineTo(w - 10, h / 2);
    ctx.stroke();

    ctx.fillStyle = 'rgba(255,255,255,0.58)';
    ctx.font = '700 11.5px system-ui, sans-serif';
    ctx.fillText('LOUD / CHORUS', 12, 20);
    ctx.fillText('SOFT / RIM', 12, h - 10);
    ctx.fillText('SIMPLE', 98, h - 10);
    ctx.fillText('BUSY', w - 44, h - 10);

    const px = 14 + state.complexity * (w - 28);
    const py = 14 + (1 - state.energy) * (h - 28);
    const grad = ctx.createRadialGradient(px, py, 2, px, py, 26);
    grad.addColorStop(0, 'rgba(212, 106, 82, 0.62)');
    grad.addColorStop(1, 'rgba(212, 106, 82, 0)');
    ctx.fillStyle = grad;
    ctx.beginPath(); ctx.arc(px, py, 26, 0, Math.PI * 2); ctx.fill();

    ctx.fillStyle = '#f29559';
    ctx.beginPath(); ctx.arc(px, py, 8, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#fff';
    ctx.lineWidth = 2;
    ctx.stroke();
  }

  function paintRollPreview(canvas) {
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
    const w = Math.max(320, Math.round(canvas.clientWidth || 840));
    const h = Math.max(80, Math.round(canvas.clientHeight || 104));
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    if (typeof ctx.setTransform === 'function') ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#121110';
    ctx.fillRect(0, 0, w, h);

    const song = state.previewSong || clientFallbackSong();
    const totalB = Math.max(4, song.total_beats || 64);
    let xCursor = 0;
    (song.clips || []).forEach((c) => {
      const cw = (c.length_beats / totalB) * w;
      ctx.fillStyle = (c.color || ROLE_COLORS[c.role] || '#5f8f92') + '2c';
      ctx.fillRect(xCursor, 0, Math.max(1, cw - 1.5), h);
      ctx.fillStyle = 'rgba(255,255,255,0.86)';
      ctx.font = '700 12px system-ui, sans-serif';
      if (cw > 28) {
        const canClip = typeof ctx.save === 'function' && typeof ctx.clip === 'function' && typeof ctx.restore === 'function';
        if (canClip) {
          ctx.save();
          ctx.beginPath();
          ctx.rect(xCursor + 2, 0, Math.max(10, cw - 4), h);
          ctx.clip();
        }
        ctx.fillText(`${c.name} (${c.bars}b)`, xCursor + 6, 16, Math.max(10, cw - 8));
        if (canClip) ctx.restore();
      }
      ctx.fillStyle = c.color || ROLE_COLORS[c.role] || '#d4845a';
      (c.notes || []).forEach((n) => {
        const nx = xCursor + ((n.start_time || 0) / totalB) * w;
        const ny = 24 + (1 - clamp((n.pitch - 35) / 22, 0, 1)) * (h - 32);
        ctx.globalAlpha = clamp((n.velocity || 90) / 127, 0.42, 0.98);
        ctx.fillRect(nx, ny, Math.max(2, ((n.duration || 0.2) / totalB) * w), 4);
      });
      ctx.globalAlpha = 1;
      xCursor += cw;
    });
  }

  /* ── Modal DOM Renderer ── */
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => {
        if (v == null || v === false) return;
        if (k === 'className') node.className = v;
        else if (k === 'style' && typeof v === 'object') Object.assign(node.style, v);
        else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
        else if (v === true) node.setAttribute(k, '');
        else node.setAttribute(k, String(v));
      });
    }
    children.flat().forEach((c) => {
      if (c == null || c === false) return;
      node.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    });
    return node;
  }

  function renderDnaStepStrip(dna) {
    if (!dna || !Array.isArray(dna.kick_grid)) return null;
    const mkRow = (lbl, grid, hitCls) =>
      el('div', { className: 'gd-step-row' },
        el('span', { className: 'gd-step-lbl' }, lbl),
        Array.from({ length: 16 }, (_, i) => {
          const on = (grid[i] || 0) > 0;
          return el('span', {
            className: 'gd-step-cell' + (i % 4 === 0 ? ' beat' : '') + (on ? (' ' + hitCls) : ''),
            title: `${lbl} · Step ${i + 1}${on ? ' (vel ' + grid[i] + ')' : ''}`,
          });
        })
      );
    return el('div', { className: 'gd-dna-steps' },
      el('div', { className: 'gd-steps-scroll' },
        mkRow('Kick', dna.kick_grid, 'hit-k'),
        mkRow('Snare', dna.snare_grid || [], 'hit-s'),
        mkRow('Hi-Hat', dna.hat_grid || [], 'hit-h')
      )
    );
  }

  const FOCUSABLE = 'button, select, input, textarea, [tabindex]';

  // The dialog is rebuilt on every change. Remember which control had keyboard
  // focus and how far the body was scrolled so neither is lost in the rebuild.
  function rememberModalView() {
    const view = { scroll: 0, focus: null };
    if (!overlayEl || typeof document === 'undefined') return view;
    const body = overlayEl.querySelector('.gd-body');
    if (body) view.scroll = body.scrollTop;
    const a = document.activeElement;
    if (a && a !== overlayEl && overlayEl.contains(a)) {
      const all = Array.from(overlayEl.querySelectorAll(FOCUSABLE));
      view.focus = { id: a.id || '', idx: all.indexOf(a), tag: a.tagName, cls: a.className || '' };
    }
    return view;
  }

  function restoreModalView(view) {
    if (!overlayEl || !view) return;
    const body = overlayEl.querySelector('.gd-body');
    if (body && view.scroll) body.scrollTop = view.scroll;
    const f = view.focus;
    if (!f) return;
    let target = f.id ? overlayEl.querySelector('#' + (window.CSS && CSS.escape ? CSS.escape(f.id) : f.id)) : null;
    if (!target && f.idx >= 0) {
      const cand = overlayEl.querySelectorAll(FOCUSABLE)[f.idx];
      if (cand && cand.tagName === f.tag) target = cand;
    }
    if (!target) target = overlayEl.querySelector('.gd-modal');
    if (target && typeof target.focus === 'function') {
      try { target.focus({ preventScroll: true }); } catch (_) { try { target.focus(); } catch (_e) {} }
    }
  }

  function renderModal() {
    if (!overlayEl || !state.open) return;
    const kept = rememberModalView();
    overlayEl.innerHTML = '';

    const xyCanvas = el('canvas', { className: 'gd-xy-canvas', 'aria-label': 'Complexity and Energy X-Y Pad' });
    const rollCanvas = el('canvas', { className: 'gd-roll', 'aria-label': 'Drum Section Roll Preview' });

    const updateXY = (ev) => {
      const r = xyCanvas.getBoundingClientRect();
      if (!r.width || !r.height) return;
      state.complexity = +clamp((ev.clientX - r.left) / r.width, 0, 1).toFixed(2);
      state.energy = +clamp(1 - (ev.clientY - r.top) / r.height, 0, 1).toFixed(2);
      state.previewSong = null;
      paintXYPad(xyCanvas);
      paintRollPreview(rollCanvas);
      const xyReadout = overlayEl.querySelector('#gdXyReadout');
      if (xyReadout) xyReadout.textContent = `Complexity ${Math.round(state.complexity * 100)}% · Energy ${Math.round(state.energy * 100)}%`;
    };
    let dragging = false;
    xyCanvas.addEventListener('pointerdown', (e) => { dragging = true; xyCanvas.setPointerCapture(e.pointerId); updateXY(e); });
    xyCanvas.addEventListener('pointermove', (e) => { if (dragging) updateXY(e); });
    xyCanvas.addEventListener('pointerup', () => { dragging = false; });
    xyCanvas.addEventListener('pointercancel', () => { dragging = false; });

    const mkSlider = (label, valText, min, max, step, val, onInput, fmtVal) => {
      const lblNode = el('span', null, label);
      const valNode = el('b', null, valText);
      return el('div', { className: 'gd-ctl' },
        el('div', { className: 'gd-ctl-top' }, lblNode, valNode),
        el('input', {
          type: 'range', min, max, step, value: val,
          onInput: (e) => {
            const v = parseFloat(e.target.value);
            const nextLbl = onInput(v, lblNode);
            if (typeof nextLbl === 'string') lblNode.textContent = nextLbl;
            if (typeof fmtVal === 'function') valNode.textContent = fmtVal(v);
            state.previewSong = null;
            paintXYPad(xyCanvas);
            paintRollPreview(rollCanvas);
          },
        })
      );
    };

    // Inline Track / Clip selector when Selected MIDI Clip or Selected Audio Clip is active
    let clipPickerRow = null;
    if (state.seed_mode === 'midi_clip' || state.seed_mode === 'audio_clip') {
      const wantKind = state.seed_mode === 'midi_clip' ? 'midi' : 'audio';
      const kindTitle = wantKind === 'midi' ? 'MIDI' : 'Audio';
      const availableClips = listSessionClips(wantKind);
      const activeKey = state.selected_source_key && availableClips.some((c) => c.key === state.selected_source_key)
        ? state.selected_source_key
        : (availableClips[0] ? availableClips[0].key : '');

      if (availableClips.length) {
        clipPickerRow = el('div', { className: 'gd-clip-picker-row' },
          el('span', { className: 'gd-lbl' }, `Session ${kindTitle} Clip:`),
          el('select', {
            id: 'gdSessionClipSelect',
            className: 'gd-clip-select',
            'aria-label': `Choose ${kindTitle} clip from session`,
            onChange: (e) => {
              const chosen = availableClips.find((x) => x.key === e.target.value);
              if (chosen) analyzeStudioClipEntry(chosen, wantKind);
            },
          }, availableClips.map((item) => el('option', { value: item.key, selected: item.key === activeKey }, item.label))),
          el('button', {
            type: 'button',
            className: 'gd-chip',
            onClick: () => {
              const chosen = availableClips.find((x) => x.key === activeKey) || availableClips[0];
              if (chosen) analyzeStudioClipEntry(chosen, wantKind);
            },
          }, '↻ Analyze Clip')
        );
      } else {
        clipPickerRow = el('div', { className: 'gd-clip-picker-row' },
          el('span', { className: 'gd-lbl' }, `Session ${kindTitle} Clips:`),
          el('span', { className: 'gd-sub-lbl', style: { flex: '1 1 auto' } }, `No ${kindTitle.toLowerCase()} clips found on session tracks yet.`),
          el('button', { type: 'button', className: 'gd-chip', onClick: pickSeedFile }, '📂 Browse Disk File…')
        );
      }
    }

    // Seed Source (4 equal columns) + Inline Clip Picker + Kit Sound Mode (3 equal columns) + Kit Preset Cards (5 equal columns)
    const kitCount = Math.max(1, state.kitPresets.length);
    const seedCard = el('div', { className: 'gd-seed-box' },
      el('div', { className: 'gd-sec-hdr' },
        el('span', { className: 'gd-lbl' }, 'Seed Groove Source'),
        state.seed_mode !== 'none' && state.seed_dna ? el('button', {
          type: 'button', className: 'gd-chip', style: { minHeight: '32px', padding: '5px 12px' },
          onClick: () => {
            state.seed_mode = 'none';
            state.seed_dna = null;
            state.sliced_kit = null;
            state.statusMsg = '';
            state.errorMsg = '';
            renderModal();
          },
        }, '✕ Clear Seed') : el('span', { className: 'gd-sub-lbl' }, 'Start fresh or pull groove & drum hits from any track clip')
      ),
      el('div', { className: 'gd-seed-grid' },
        [
          { id: 'none',       label: '✨ Empty Session (Fresh)' },
          { id: 'midi_clip',  label: '🎹 Selected MIDI Clip' },
          { id: 'audio_clip', label: '🎙 Selected Audio Clip' },
        ].map((m) => el('button', {
          type: 'button',
          className: 'gd-chip' + (state.seed_mode === m.id ? ' on' : ''),
          onClick: () => {
            if (m.id === 'none') {
              state.seed_mode = 'none';
              state.errorMsg = '';
              if (state.kit_mode === 'sliced_from_audio') state.kit_mode = 'new_kit';
              renderModal();
            } else {
              captureSelectedStudioClip(m.id === 'midi_clip' ? 'midi' : 'audio');
            }
          },
        }, m.label)),
        el('button', { type: 'button', className: 'gd-chip', onClick: pickSeedFile }, '📂 Pick Audio / MIDI File…')
      ),
      clipPickerRow,
      state.seed_mode !== 'none' && state.seed_dna ? (() => {
        const varSpan = el('span', null, `Variation ${Math.round(state.variation * 100)}%`);
        return el('div', { className: 'gd-dna-pill' },
          el('span', null, '🧬 ' + state.seed_dna.summary),
          el('label', { style: { marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: '8px', fontWeight: 700 } },
            varSpan,
            el('input', {
              type: 'range', min: 0, max: 1, step: 0.05, value: state.variation,
              onInput: (e) => {
                state.variation = parseFloat(e.target.value);
                state.previewSong = null;
                varSpan.textContent = `Variation ${Math.round(state.variation * 100)}%`;
                paintXYPad(xyCanvas);
                paintRollPreview(rollCanvas);
              },
            })
          )
        );
      })() : null,
      state.seed_mode !== 'none' && state.seed_dna ? renderDnaStepStrip(state.seed_dna) : null,
      el('div', { className: 'gd-sec-hdr', style: { marginTop: '2px' } },
        el('span', { className: 'gd-lbl' }, 'Kit Sound Mode'),
        el('span', { className: 'gd-sub-lbl' }, state.kit_mode === 'new_kit' ? 'Choose a multi-velocity studio drum kit below' : '')
      ),
      el('div', { className: 'gd-kitmode-grid' },
        [
          { id: 'sliced_from_audio', label: '🔪 Pull Samples From Audio Clip (Sliced Kit)' },
          { id: 'new_kit',           label: '🥁 Use Groove Only + New Kit' },
          { id: 'current_kit',       label: '🎛 Keep Current Track Kit' },
        ].map((km) => el('button', {
          type: 'button',
          className: 'gd-chip' + (state.kit_mode === km.id ? ' on' : ''),
          onClick: () => {
            state.kit_mode = km.id;
            if (km.id === 'sliced_from_audio' && state.seed_audio_path && !state.sliced_kit) {
              analyzeSeedFile(state.seed_audio_path, state.seed_name);
              return;
            }
            renderModal();
          },
        }, km.label))
      ),
      state.kit_mode === 'new_kit' ? el('div', {
        className: 'gd-kits-grid',
        role: 'group',
        'aria-label': 'Studio Drum Kit Presets',
      }, state.kitPresets.map((kp) => el('button', {
        type: 'button',
        className: 'gd-kit-card' + (state.kit_preset === kp.id ? ' on' : ''),
        onClick: () => { state.kit_preset = kp.id; renderModal(); },
      }, el('b', null, `🥁 ${kp.label}`), el('small', null, kp.subtitle || 'Multi-velocity studio kit')))) : null
    );

    // 12 Style Cards in exact 4x3 / 3x4 / 2x6 grid (zero empty slots)
    const styleSection = el('div', { style: { display: 'flex', flexDirection: 'column', gap: '8px' } },
      el('div', { className: 'gd-sec-hdr' },
        el('span', { className: 'gd-lbl' }, 'Drummer Style & Pocket'),
        el('span', { className: 'gd-sub-lbl' }, `${state.styles.length} studio drummer styles`)
      ),
      el('div', { className: 'gd-styles' },
        state.styles.map((s) => el('button', {
          type: 'button',
          className: 'gd-style-card' + (state.style === s.id ? ' on' : ''),
          onClick: () => {
            state.style = s.id;
            if (!state.syncBpm) state.bpm = s.bpm;
            if (state.seed_mode === 'none') {
              state.swing = s.swing;
              state.pocket_ms = s.pocket_ms;
              state.complexity = s.complexity;
              state.energy = s.energy;
            }
            state.previewSong = null;
            renderModal();
          },
        },
          el('b', null, el('span', null, s.label), el('span', { className: 'gd-style-bpm' }, `${s.bpm} BPM`)),
          el('small', null, s.subtitle)
        ))
      )
    );

    // Song Structure Presets (4 equal columns) + Full-Width Section Pills
    const BAR_CYCLE = [2, 4, 8, 12, 16];
    const arrValues = Object.values(state.arrangements);
    const sectionRow = el('div', { style: { display: 'flex', flexDirection: 'column', gap: '10px' } },
      el('div', { className: 'gd-sec-hdr' },
        el('span', { className: 'gd-lbl' }, `Song Structure (${totalBarsOfSections()} Bars · Click any section pill to cycle length)`),
        el('button', {
          type: 'button', className: 'gd-chip', style: { minHeight: '34px', padding: '6px 14px' },
          onClick: () => {
            state.sections.push({ name: 'Chorus', role: 'chorus', bars: 8 });
            state.previewSong = null;
            renderModal();
          },
        }, '+ Add Section')
      ),
      el('div', {
        className: 'gd-arr-grid',
      }, arrValues.map((arr) => el('button', {
        type: 'button',
        className: 'gd-chip' + (state.arrangement === arr.id ? ' on' : ''),
        onClick: () => {
          state.arrangement = arr.id;
          state.sections = arr.sections.map((sec) => Object.assign({}, sec));
          state.previewSong = null;
          renderModal();
        },
      }, arr.label))),
      el('div', { className: 'gd-secs' },
        state.sections.map((sec, idx) => el('span', {
          className: 'gd-sec-pill',
          title: 'Click to cycle section length (2b / 4b / 8b / 12b / 16b)',
          style: { background: ROLE_COLORS[sec.role] || '#5f8f92' },
          onClick: () => {
            const ci = BAR_CYCLE.indexOf(sec.bars);
            sec.bars = BAR_CYCLE[(ci + 1) % BAR_CYCLE.length];
            state.previewSong = null;
            renderModal();
          },
        }, el('span', null, `${sec.name} · ${sec.bars} bars`), state.sections.length > 1 ? el('button', {
          type: 'button',
          'aria-label': `Remove ${sec.name}`,
          onClick: (ev) => {
            ev.stopPropagation();
            state.sections.splice(idx, 1);
            state.previewSong = null;
            renderModal();
          },
        }, '×') : null))
      )
    );

    const modal = el('div', { className: 'gd-modal', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Groove Drummer', tabindex: -1 },
      el('div', { className: 'gd-hdr gd-head' },
        el('div', null,
          el('h2', null, '🥁 Groove Drummer · Virtual Session Drummer'),
          el('p', null, 'Generate a breathing, humanized multi-section drum track with turnarounds, fills & locators — or seed from any MIDI or Audio clip in your session.')
        ),
        el('button', { type: 'button', className: 'gd-btn', onClick: closeModal }, '✕ Close')
      ),
      el('div', { className: 'gd-body' },
        seedCard,
        styleSection,
        el('div', { className: 'gd-mid' },
          el('div', { className: 'gd-xy-wrap' },
            xyCanvas,
            el('div', { id: 'gdXyReadout', style: { color: 'var(--tx0, #ebe5dc)', fontWeight: 700, fontSize: '13px' } },
              `Complexity ${Math.round(state.complexity * 100)}% · Energy ${Math.round(state.energy * 100)}%`)
          ),
          el('div', { className: 'gd-sliders' },
            mkSlider(
              synced() ? 'Tempo (Synced)' : 'Tempo (Custom)',
              `${effectiveBpm()} BPM`, 50, 200, 1, effectiveBpm(),
              (v) => {
                if (keepsTheSongsTempos()) return 'Tempo (Synced)';
                state.syncBpm = false;
                state.bpm = v;
                const sb = overlayEl && overlayEl.querySelector('#gdSyncBpmBtn');
                if (sb) sb.classList.remove('on');
                return 'Tempo (Custom)';
              },
              (v) => `${Math.round(v)} BPM`
            ),
            mkSlider('Swing Feel', `${Math.round(50 + state.swing * 38)}%`, 0, 0.65, 0.01, state.swing, (v) => { state.swing = v; }, (v) => `${Math.round(50 + v * 38)}%`),
            mkSlider('Pocket (Backbeat)', `${state.pocket_ms >= 0 ? '+' : ''}${state.pocket_ms} ms`, -10, 25, 1, state.pocket_ms, (v) => { state.pocket_ms = v; }, (v) => `${v >= 0 ? '+' : ''}${v} ms`),
            mkSlider('Humanize & Drift', `${Math.round(state.humanize * 100)}%`, 0, 1, 0.02, state.humanize, (v) => { state.humanize = v; }, (v) => `${Math.round(v * 100)}%`),
            mkSlider('Turnaround Fills', `${Math.round(state.fill_amount * 100)}%`, 0, 1, 0.02, state.fill_amount, (v) => { state.fill_amount = v; }, (v) => `${Math.round(v * 100)}%`),
            el('div', { className: 'gd-ctl' },
              el('div', { className: 'gd-ctl-top' }, el('span', null, 'Pattern Seed'), el('b', null, `#${state.seed}`)),
              el('div', { className: 'gd-seed-actions' },
                el('button', {
                  type: 'button', className: 'gd-chip', style: { minHeight: '36px', padding: '6px 10px' },
                  onClick: () => { state.seed = Math.floor(Math.random() * 9000) + 1; state.previewSong = null; renderModal(); },
                }, '🎲 Reroll'),
                el('button', {
                  type: 'button', id: 'gdSyncBpmBtn', className: 'gd-chip' + (synced() ? ' on' : ''), style: { minHeight: '36px', padding: '6px 10px' },
                  onClick: () => { if (keepsTheSongsTempos()) return; state.syncBpm = !state.syncBpm; renderModal(); },
                }, 'Sync BPM')
              )
            )
          )
        ),
        sectionRow,
        rollCanvas
      ),
      el('div', { className: 'gd-ftr gd-foot' },
        el('div', { className: 'gd-row' },
          el('button', {
            type: 'button', className: 'gd-btn',
            onClick: previewGrooveAndTurnaround,
          }, state.auditioning ? '⏹ Stop Preview' : (state.auditionPending ? '⏹ Cancel Preview' : '▶ Preview Groove & Turnaround')),
          state.statusMsg ? el('span', { className: 'gd-status' }, state.statusMsg) : null,
          state.errorMsg ? el('span', { className: 'gd-err' }, state.errorMsg) : null
        ),
        el('button', {
          type: 'button',
          className: 'gd-btn primary',
          disabled: state.busy,
          onClick: generateArrangement,
        }, state.busy ? 'Generating Drum Track…' : '🥁 Generate Drum Track & Sections')
      )
    );

    // Only the first paint after opening eases in; later rebuilds (every chip,
    // seed or session change) must not replay the entrance and flash the dialog.
    if (!animateOpen) modal.style.animation = 'none';
    animateOpen = false;
    overlayEl.appendChild(modal);
    restoreModalView(kept);
    requestAnimationFrame(() => {
      paintXYPad(xyCanvas);
      paintRollPreview(rollCanvas);
      // The canvases only take their full height once painted, so the body can
      // now scroll as far as it did before the rebuild: put it back exactly.
      const body = modal.isConnected ? modal.querySelector('.gd-body') : null;
      if (body && kept.scroll && body.scrollTop !== kept.scroll) body.scrollTop = kept.scroll;
    });
  }

  async function loadPresetsOnce() {
    try {
      const res = await fetch('/api/daw/groove_drummer/presets', { headers: authHeaders() });
      if (!res.ok) return;
      const d = await res.json();
      if (d && d.ok) {
        if (Array.isArray(d.styles) && d.styles.length) state.styles = d.styles;
        if (Array.isArray(d.kit_presets) && d.kit_presets.length) state.kitPresets = d.kit_presets;
        if (Array.isArray(d.arrangements) && d.arrangements.length) {
          const map = {};
          d.arrangements.forEach((a) => { map[a.id] = a; });
          state.arrangements = map;
        }
        renderModal();
      }
    } catch (_) {}
  }

  function openModal(opts) {
    injectStyles();
    if (!overlayEl && typeof document !== 'undefined') {
      overlayEl = document.createElement('div');
      overlayEl.id = 'grooveDrummerOverlay';
      overlayEl.className = 'gd-overlay';
      overlayEl.addEventListener('pointerdown', (e) => {
        if (e.target === overlayEl) closeModal();
      });
      document.body.appendChild(overlayEl);
    }
    const wasOpen = state.open;
    if (!wasOpen && typeof document !== 'undefined') {
      const a = document.activeElement;
      returnFocusEl = a && a !== document.body && !(overlayEl && overlayEl.contains(a)) ? a : null;
    }
    state.open = true;
    if (!wasOpen) animateOpen = true;
    if (overlayEl) overlayEl.hidden = false;
    if (opts && opts.seedFromSelection) {
      captureSelectedStudioClip();
    } else {
      ensureLiveRegionsLoaded().then(() => { if (state.open) renderModal(); }).catch(() => {});
      renderModal();
    }
    // Keyboard and screen-reader users start inside the dialog, not behind it.
    if (!wasOpen && overlayEl && typeof document !== 'undefined' && !overlayEl.contains(document.activeElement)) {
      const m = overlayEl.querySelector('.gd-modal');
      if (m) { try { m.focus({ preventScroll: true }); } catch (_) { try { m.focus(); } catch (_e) {} } }
    }
    loadPresetsOnce();
  }

  function closeModal() {
    stopAudition();
    const hadFocus = !!overlayEl && typeof document !== 'undefined' && overlayEl.contains(document.activeElement);
    state.open = false;
    if (overlayEl) overlayEl.hidden = true;
    const back = returnFocusEl;
    returnFocusEl = null;
    if (hadFocus && back && back.isConnected && typeof back.focus === 'function') {
      try { back.focus({ preventScroll: true }); } catch (_) { try { back.focus(); } catch (_e) {} }
    }
  }

  /* ── Auto-mount Toolbar Buttons Below #transport (.arr-tools & .sg-bar) + Create Menu Entry ── */
  function bindHxLifecycleHooks() {
    const HX = typeof window !== 'undefined' ? window.HX : null;
    if (!HX) return;

    HX.openGrooveDrummer = openModal;
    HX.grooveDrummer = {
      open: openModal,
      close: closeModal,
      generate: generateArrangement,
      analyzeSeedFile,
      captureSelectedStudioClip,
      listSessionClips,
      mountTriggers,
      state,
    };

    if (!hxEventsBound && typeof HX.on === 'function') {
      hxEventsBound = true;
      HX.on('view', () => {
        mountTriggers();
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(mountTriggers);
      });
      HX.on('session', () => {
        mountTriggers();
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(mountTriggers);
      });
      HX.on('session-light', () => {
        if (state.open) renderModal();
        mountTriggers();
      });
    }

    if (!mountWrapped && typeof HX.mountArrange === 'function' && typeof HX.mountSession === 'function') {
      mountWrapped = true;
      const origMountArrange = HX.mountArrange;
      HX.mountArrange = function () {
        const res = origMountArrange.apply(this, arguments);
        mountTriggers();
        return res;
      };
      const origMountSession = HX.mountSession;
      HX.mountSession = function () {
        const res = origMountSession.apply(this, arguments);
        mountTriggers();
        return res;
      };
    }
  }

  function mountTriggers() {
    if (typeof document === 'undefined') return;
    injectStyles();
    bindHxLifecycleHooks();

    // Never leave #btnGrooveDrummer inside #transport
    const oldInTransport = document.querySelector && document.querySelector('#transport #btnGrooveDrummer');
    if (oldInTransport && oldInTransport.parentNode) {
      oldInTransport.parentNode.removeChild(oldInTransport);
    }

    const mkDrumIcon = () => {
      const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      s.setAttribute('width', '14');
      s.setAttribute('height', '14');
      s.setAttribute('viewBox', '0 0 16 16');
      s.setAttribute('fill', 'none');
      s.setAttribute('aria-hidden', 'true');
      s.setAttribute('class', 'gd-ico');
      s.innerHTML = '<rect x="1.5" y="1.5" width="5.5" height="5.5" rx="1.4" stroke="currentColor" stroke-width="1.35"/><rect x="9" y="1.5" width="5.5" height="5.5" rx="1.4" fill="currentColor" fill-opacity="0.28" stroke="currentColor" stroke-width="1.35"/><rect x="1.5" y="9" width="5.5" height="5.5" rx="1.4" fill="currentColor" fill-opacity="0.28" stroke="currentColor" stroke-width="1.35"/><rect x="9" y="9" width="5.5" height="5.5" rx="1.4" stroke="currentColor" stroke-width="1.35"/>';
      return s;
    };

    // 1. Arrange View toolbar directly below #transport (.arr-tools)
    const arrTools = document.querySelector && document.querySelector('.arr-tools');
    if (arrTools && !arrTools.querySelector('#btnGrooveDrummer')) {
      const stale = document.getElementById('btnGrooveDrummer');
      if (stale && stale.parentNode) stale.parentNode.removeChild(stale);
      const btn = el('button', {
        type: 'button',
        id: 'btnGrooveDrummer',
        className: 'btn ghost gd-topbtn',
        'data-pin': '1',
        'aria-haspopup': 'dialog',
        title: 'Groove Drummer: generate humanized drum tracks, sections, turnarounds & fills (or seed from an audio/MIDI clip)',
        'data-info': 'Groove Drummer: auto-generate humanized drum tracks, sections, turnarounds & fills (or seed from your own audio/MIDI loop)',
        onClick: () => openModal(),
      }, mkDrumIcon(), el('span', null, 'Groove Drummer'));
      const arrangerBtn = arrTools.querySelector('#arrangerBtn');
      const autoBtn = arrTools.querySelector('#autoModeBtn');
      if (arrangerBtn && arrangerBtn.parentNode === arrTools) {
        arrTools.insertBefore(btn, arrangerBtn);
      } else if (autoBtn && autoBtn.parentNode === arrTools) {
        arrTools.insertBefore(btn, autoBtn.nextSibling);
      } else {
        arrTools.appendChild(btn);
      }
      if (arrTools._hxOverflow && typeof arrTools._hxOverflow.reflow === 'function') {
        arrTools._hxOverflow.reflow(true);
      }
    }

    // 2. Session View toolbar directly below #transport (.sg-bar)
    const sgBar = document.querySelector && document.querySelector('.sg-bar');
    if (sgBar && !sgBar.querySelector('#btnGrooveDrummerSession')) {
      const sesBtn = el('button', {
        type: 'button',
        id: 'btnGrooveDrummerSession',
        className: 'btn ghost sg-bar-btn gd-topbtn',
        'data-pin': '1',
        'aria-haspopup': 'dialog',
        title: 'Groove Drummer: generate humanized drum tracks, sections, turnarounds & fills (or seed from an audio/MIDI clip)',
        'data-info': 'Groove Drummer: auto-generate humanized drum tracks, sections, turnarounds & fills (or seed from your own audio/MIDI loop)',
        onClick: () => openModal(),
      }, mkDrumIcon(), el('span', null, 'Groove Drummer'));
      const spacer = sgBar.querySelector('.hx-bar-spacer');
      if (spacer && spacer.parentNode === sgBar) {
        sgBar.insertBefore(sesBtn, spacer);
      } else {
        sgBar.appendChild(sesBtn);
      }
      if (sgBar._hxOverflow && typeof sgBar._hxOverflow.reflow === 'function') {
        sgBar._hxOverflow.reflow(true);
      }
    }

    // 3. Create ▾ menu entry
    const createPop = document.getElementById('createPop');
    if (createPop && !document.getElementById('btnCreateGrooveDrummer')) {
      const item = el('button', {
        type: 'button',
        id: 'btnCreateGrooveDrummer',
        className: 'top-pop-item',
        role: 'menuitem',
        onClick: () => {
          createPop.hidden = true;
          openModal();
        },
      }, el('span', null, '🥁 Groove Drummer (Auto Drum Track & Sections)…'));
      createPop.appendChild(item);
    }
  }

  function scheduleStartupMounts() {
    mountTriggers();
    if (typeof requestAnimationFrame === 'function') {
      requestAnimationFrame(() => {
        mountTriggers();
        requestAnimationFrame(mountTriggers);
      });
    }
    if (typeof setTimeout === 'function') {
      setTimeout(mountTriggers, 40);
      setTimeout(mountTriggers, 180);
    }
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', scheduleStartupMounts);
    } else {
      scheduleStartupMounts();
    }
    document.addEventListener('keydown', (e) => {
      const HX = window.HX;
      if (!state.open && HX && (HX.modalOpen() || (HX.noEngineScreen && HX.noEngineScreen()))) return;
      if (e.key === 'Escape' && state.open) {
        e.stopPropagation();
        closeModal();
      }
    });
  }
  if (typeof window !== 'undefined') {
    window.HX = window.HX || {};
    bindHxLifecycleHooks();
  }
})();
