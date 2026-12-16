/* HypnoHarmony — Interactive UI Controller & Live Pitch/Harmony Visualizer */
(() => {
  'use strict';

  const N_PARAMS = 64; // HH_NUM_PARAMS
  const P = {
    MODE: 0, KEY: 1, SCALE: 2, LEAD_LEVEL: 3, HARM_LEVEL: 4, OUTPUT_GAIN: 5,
    GLIDE_MS: 6, SC_SENS: 7, SC_SMOOTH: 8, BASS_WEIGHT: 9,
    HUMANIZE: 10, PITCH_DRIFT: 11, TIME_SPREAD: 12, VIB_DEPTH: 13, VIB_RATE: 14,
    CONSONANT_BYPASS: 15, CHOIR_UNISON: 16, VOCODER_EXPR: 17, VOCODER_SYNTH: 18, VOCODER_RELEASE: 19,
    LEAD_COMP: 20, LEAD_AIR: 21, HARM_WIDTH: 22, HARM_WARMTH: 23, HARM_TUCK: 24,
    REVERB_MIX: 25, REVERB_SIZE: 26, REVERB_HARM_SEND: 27,
    DELAY_MIX: 28, DELAY_MS: 29, DELAY_FB: 30, DELAY_DUCK: 31,
    V1_ON: 32,
    VOICE_LEADING: 60, HOLD: 61, PRISM_SNAP: 62, TAPE_GRIT: 63
  };
  const MODE_NAMES = ['Auto Sidechain', 'Scale Smart', 'MIDI Chord', 'Vocoder MIDI'];

  /* Defaults and ranges mirror hh_param_table in src/hh_params.h */
  const DEFAULTS = [
    0, 10, 1, 1.0, 0.65, 0, 45, 0.65, 0.60, 0.70,
    0.65, 9, 14, 10, 5.3, 0.85, 0.20, 0.55, 0, 160,
    0.25, 1.0, 1.0, -0.15, 0.50, 0.22, 0.55, 0.45, 0.12, 283, 0.28, 0.60,
    1, 6, 0.78, 0.48, 1.2, 11, 0.75,
    1, 4, 0.74, -0.48, -1.4, 16, 0.85,
    0, 8, 0.62, -0.78, 2.0, 22, 0.90,
    0, 2, 0.58, 0.78, -2.2, 26, 0.95,
    0.60, 0, 0, 0
  ];
  const RANGE = [
    [0,3],[0,11],[0,7],[0,1.5],[0,1.5],[-18,12],[5,150],[0,1],[0,1],[0,1],
    [0,1],[0,25],[0,35],[0,35],[3.5,7.5],[0,1],[0,1],[0,1],[0,1],[20,800],
    [0,1],[-6,6],[0,1.5],[-1,1],[0,1],[0,1],[0.1,1],[0,1],[0,1],[40,600],[0,0.75],[0,1]
  ];
  for (let v = 0; v < 4; v++) RANGE.push([0,1],[0,14],[0,1],[-1,1],[-12,12],[0,40],[0,1]);
  RANGE.push([0,1],[0,1],[0,1],[0,1]);

  const KEYS = ['C','C#','D','Eb','E','F','F#','G','Ab','A','Bb','B'];
  const SCALES = ['Major','Minor','Harmonic Minor','Dorian','Mixolydian','Pentatonic Maj','Pentatonic Min','Blues'];
  const QUALS = ['Maj','Min','7','Min7'];
  const INTERVALS = [
    'Octave Down (-8ve)', 'Low 6th', 'Low 5th', 'Low 4th', 'Low 3rd', 'Unison Double',
    'High 3rd', 'High 4th', 'High 5th', 'High 6th', 'Octave Up (+8ve)',
    'Smart Chord Low', 'Smart Chord Mid', 'Smart Chord High', 'Smart Chord Top'
  ];
  const VOICE_COLORS = ['#f5b951', '#53e3d3', '#a78bfa', '#fb7185'];
  const pct = v => Math.round(v*100)+'%';

  const META = {
    [P.LEAD_LEVEL]:       { label: 'Lead',       fmt: pct },
    [P.HARM_LEVEL]:       { label: 'Harmony',    fmt: pct },
    [P.OUTPUT_GAIN]:      { label: 'Output',     fmt: v => (v>=0?'+':'')+v.toFixed(1)+' dB' },
    [P.GLIDE_MS]:         { label: 'Glide',      fmt: v => Math.round(v)+' ms' },
    [P.SC_SENS]:          { label: 'SC Sens',    fmt: pct },
    [P.SC_SMOOTH]:        { label: 'Stability',  fmt: pct },
    [P.BASS_WEIGHT]:      { label: 'Bass Lock',  fmt: pct },
    [P.HUMANIZE]:         { label: 'Humanize',   fmt: pct },
    [P.PITCH_DRIFT]:      { label: 'Pitch Drift',fmt: v => Math.round(v)+' ct' },
    [P.TIME_SPREAD]:      { label: 'Time Spread',fmt: v => Math.round(v)+' ms' },
    [P.VIB_DEPTH]:        { label: 'Vibrato',    fmt: v => Math.round(v)+' ct' },
    [P.VIB_RATE]:         { label: 'Vib Rate',   fmt: v => v.toFixed(1)+' Hz' },
    [P.CONSONANT_BYPASS]: { label: 'Consonant',  fmt: pct },
    [P.CHOIR_UNISON]:     { label: 'Choir 2x',   fmt: pct },
    [P.VOCODER_EXPR]:     { label: 'MIDI Expr',  fmt: pct },
    [P.VOCODER_SYNTH]:    { label: 'Voc Synth',  fmt: pct },
    [P.VOCODER_RELEASE]:  { label: 'MIDI Rel',   fmt: v => Math.round(v)+' ms' },
    [P.LEAD_COMP]:        { label: 'Lead Comp',  fmt: pct },
    [P.LEAD_AIR]:         { label: 'Lead Air',   fmt: v => (v>=0?'+':'')+v.toFixed(1)+' dB' },
    [P.HARM_WIDTH]:       { label: 'Width',      fmt: pct },
    [P.HARM_WARMTH]:      { label: 'Harm Tone',  fmt: v => v < -0.05 ? 'Warm' : (v > 0.05 ? 'Airy' : 'Flat') },
    [P.HARM_TUCK]:        { label: 'Lead Pocket',fmt: pct },
    [P.REVERB_MIX]:       { label: 'Reverb',     fmt: pct },
    [P.REVERB_SIZE]:      { label: 'Hall Size',  fmt: pct },
    [P.REVERB_HARM_SEND]: { label: 'Harm Verb',  fmt: pct },
    [P.DELAY_MIX]:        { label: 'Delay',      fmt: pct },
    [P.DELAY_MS]:         { label: 'Delay Time', fmt: v => Math.round(v)+' ms' },
    [P.DELAY_FB]:         { label: 'Feedback',   fmt: pct },
    [P.DELAY_DUCK]:       { label: 'Delay Duck', fmt: pct },
    [P.VOICE_LEADING]:    { label: 'Voice Lead', fmt: pct },
    [P.PRISM_SNAP]:       { label: 'Prism Snap', fmt: pct },
    [P.TAPE_GRIT]:        { label: 'Tape Grit',  fmt: pct }
  };
  for (let v = 0; v < 4; v++) {
    const b = P.V1_ON + v * 7;
    META[b + 2] = { label: 'Level',  fmt: pct };
    META[b + 3] = { label: 'Pan',    fmt: x => Math.abs(x)<0.04 ? 'C' : (x<0 ? 'L'+Math.round(-x*100) : 'R'+Math.round(x*100)) };
    META[b + 4] = { label: 'Gender', fmt: x => (x>=0?'+':'')+x.toFixed(1) };
    META[b + 5] = { label: 'Timing', fmt: x => Math.round(x)+' ms' };
    META[b + 6] = { label: 'Human',  fmt: pct };
  }
  Object.keys(META).forEach(k => {
    META[k].min = RANGE[k][0]; META[k].max = RANGE[k][1]; META[k].def = DEFAULTS[k];
  });

  /* One plain-language sentence per control (shown on hover) */
  const TIPS = {
    [P.LEAD_LEVEL]: 'Volume of your original lead vocal in the output.',
    [P.HARM_LEVEL]: 'Overall volume of all harmony voices together.',
    [P.OUTPUT_GAIN]: 'Final output volume of the plug-in, after everything else.',
    [P.GLIDE_MS]: 'How smoothly the harmony voices slide from one note to the next.',
    [P.SC_SENS]: 'How easily the sidechain chord detection reacts to your band.',
    [P.SC_SMOOTH]: 'Higher values hold each detected chord longer so harmonies do not flicker.',
    [P.BASS_WEIGHT]: 'How much the bass note decides the chord root.',
    [P.HUMANIZE]: 'Master amount of natural, human-sounding variation: each voice gets its own vibrato, timing and pitch drift.',
    [P.PITCH_DRIFT]: 'Small slow pitch wander, like a real singer, in cents.',
    [P.TIME_SPREAD]: 'Small timing differences between voices so they do not sound robotic.',
    [P.VIB_DEPTH]: 'How wide the harmony vibrato is, in cents.',
    [P.VIB_RATE]: 'How fast the harmony vibrato wobbles.',
    [P.CONSONANT_BYPASS]: 'Keeps S, T and breath sounds out of the harmonies so they stay clean.',
    [P.CHOIR_UNISON]: 'Doubles each harmony voice for a bigger, choir-like sound.',
    [P.VOCODER_EXPR]: 'How much of your vibrato and pitch expression the MIDI-played voices keep.',
    [P.VOCODER_SYNTH]: 'Blends in a synth-like tone under the MIDI voices for a classic vocoder sound.',
    [P.VOCODER_RELEASE]: 'How long MIDI-played voices keep ringing after you let go of a key.',
    [P.LEAD_COMP]: 'Gentle compression that evens out the lead vocal level.',
    [P.LEAD_AIR]: 'Adds or removes high-end brightness on the lead vocal.',
    [P.HARM_WIDTH]: 'How wide the harmonies spread across the stereo field.',
    [P.HARM_WARMTH]: 'Tone of the harmonies: turn left for warmer, right for airier.',
    [P.HARM_TUCK]: 'Carves space in the harmonies so the lead vocal stays in front.',
    [P.REVERB_MIX]: 'Amount of reverb on the whole vocal.',
    [P.REVERB_SIZE]: 'Size of the reverb space, from small room to large hall.',
    [P.REVERB_HARM_SEND]: 'Extra reverb on the harmonies only, to sit them behind the lead.',
    [P.DELAY_MIX]: 'Amount of echo (delay) on the vocal.',
    [P.PRISM_SNAP]: 'Locks harmonies tightly to exact chord pitches for a glassy Messina/Prismizer choir.',
    [P.TAPE_GRIT]: 'Adds warm analog tape saturation and subtle preamp crunch to the vocal stack.',
    [P.DELAY_MS]: 'Time between echoes.',
    [P.DELAY_FB]: 'How many times the echo repeats.',
    [P.DELAY_DUCK]: 'Turns the echo down while you sing and lets it come up in the gaps.',
    [P.VOICE_LEADING]: 'In chord modes, voices keep shared notes and move by the smallest step, like real backing singers.',
    [P.KEY]: 'The key of your song. In Auto Sidechain it is the starting point; the plug-in then follows the key it hears.',
    [P.SCALE]: 'The scale of your song; harmonies stay inside its notes.'
  };
  const VOICE_TIPS = [
    'Turns this harmony voice on or off.',
    'Which note this voice sings, relative to your lead (for example a 3rd above).',
    'Volume of this harmony voice.',
    'Where this voice sits left to right in the stereo field.',
    'Changes the vocal character: left for deeper and darker, right for lighter and brighter.',
    'Delays this voice slightly so it sounds like a separate singer.',
    'How much natural variation this voice gets from the Humanize settings.'
  ];

  /* Mode-aware dimming: which modes each control actually affects */
  const MODE_ONLY = {
    [P.SC_SENS]: [[0], 'Only used in Auto Sidechain mode.'],
    [P.SC_SMOOTH]: [[0], 'Only used in Auto Sidechain mode.'],
    [P.BASS_WEIGHT]: [[0], 'Only used in Auto Sidechain mode.'],
    [P.VOCODER_EXPR]: [[3], 'Only used in Vocoder MIDI mode.'],
    [P.VOCODER_SYNTH]: [[3], 'Only used in Vocoder MIDI mode.'],
    [P.VOCODER_RELEASE]: [[3], 'Only used in Vocoder MIDI mode.'],
    [P.VOICE_LEADING]: [[0, 2], 'Only used in the chord modes (Auto Sidechain and MIDI Chord).'],
    [P.KEY]: [[0, 1, 2], 'Not used in Vocoder MIDI mode: the notes you hold set the harmony.'],
    [P.SCALE]: [[0, 1, 2], 'Not used in Vocoder MIDI mode: the notes you hold set the harmony.']
  };

  const HELP = [
    ['Auto Sidechain: quick start', [
      'Insert HypnoHarmony on your <b>lead vocal</b> track and set your song\'s <b>Key</b> and <b>Scale</b> in <b>Chord &amp; Scale Brain</b> (it starts there, then keeps listening).',
      'Send your <b>band, bass or keys bus</b> to HypnoHarmony\'s <b>sidechain input</b> (in your DAW\'s sidechain menu). The light next to the chord readout turns on when it hears them.',
      'Sing. The harmonies follow the chords it hears. Pick each voice\'s interval in the voice cards and turn voices on with the numbered buttons.',
      'Blend with <b>Harmony</b> level, raise <b>Voice Lead</b> for smoother movement, and press <b>Hold</b> (H) to freeze a chord like a pad.'
    ]],
    ['Scale Smart: quick start', [
      'Insert HypnoHarmony on your <b>lead vocal</b> track.',
      'Open <b>Chord &amp; Scale Brain</b> and set the <b>Key</b> and <b>Scale</b> of your song.',
      'Pick an interval for each voice (for example High 3rd and Low 3rd) and turn the voices on.',
      'Use <b>Humanize</b> to make the voices sound natural, then blend with <b>Harmony</b> level and <b>Width</b>.'
    ]],
    ['MIDI Chord: quick start', [
      'Insert HypnoHarmony on your <b>lead vocal</b> track.',
      'Route a <b>MIDI track or keyboard</b> to HypnoHarmony (or click the on-screen keyboard to try it).',
      'Play or draw your chords, then sing. The voices pick notes from the chord you play.',
      'Raise <b>Voice Lead</b> for smooth backing-singer movement, and press <b>Hold</b> (H) to sustain the current harmony.'
    ]],
    ['Vocoder MIDI: quick start', [
      'Insert HypnoHarmony on your <b>lead vocal</b> track. Your lead passes through untouched.',
      'Route a <b>MIDI track or keyboard</b> to HypnoHarmony (or click the on-screen keyboard to try it).',
      'Hold notes while you sing: each held note becomes a harmony voice singing your words.',
      'Shape it with <b>MIDI Rel</b> (how long notes ring), <b>MIDI Expr</b> (keeps your vibrato) and <b>Voc Synth</b> (classic vocoder tone).'
    ]]
  ];

  const HAS_BRIDGE = !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.hh);
  const $ = (id) => document.getElementById(id);
  const esc = (t) => String(t).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const clampId = (id, v) => Math.max(RANGE[id][0], Math.min(RANGE[id][1], v));

  let state = DEFAULTS.slice();
  let stateB = null;
  let slotIsB = false;
  let builtinPresets = [
    { name: 'Band Follow (3-Part)', category: 'Auto Chord Follow', desc: 'Listens to bass, guitar & synth sidechain for lush human 3-part chord harmonies', values: null },
    { name: 'Live Keyboard Choir (Dry + Keys)', category: 'Vocoder & Live MIDI', desc: 'Dry lead passes through cleanly; harmonies ONLY play the exact MIDI keys you hold!', values: null }
  ];
  let userPresets = [];
  let favorites = new Set();
  let currentKey = null;     // 'b:<name>' or 'u:<name>'
  let currentValues = null;  // values the current preset loaded with (for the edited dot)
  let browserCat = 'All';
  let browserQuery = '';
  let pendingSave = null;
  const knobs = new Map();
  let preSoloMask = null;
  let soloVoice = -1;
  let lastMidiHeld = new Set();
  const uiHeldKeys = new Set();
  const pitchHistory = [];
  const MAX_HIST = 140;

  function post(msg) {
    if (HAS_BRIDGE) window.webkit.messageHandlers.hh.postMessage(msg);
  }

  function midiToName(m) {
    if (!m || m < 24) return '--';
    const r = Math.round(m);
    return KEYS[(r % 12 + 12) % 12] + (Math.floor(r / 12) - 1);
  }

  /* Interval between a harmony note and the lead, in standard names ("major 3rd above") */
  const INT_NAMES = ['unison', 'minor 2nd', 'major 2nd', 'minor 3rd', 'major 3rd', '4th', 'tritone',
                     '5th', 'minor 6th', 'major 6th', 'minor 7th', 'major 7th'];
  function intervalText(harm, lead) {
    if (!harm || !lead || harm < 24 || lead < 24) return null;
    const d = Math.round(harm) - Math.round(lead);
    const a = Math.abs(d), oct = Math.floor(a / 12), r = a % 12;
    let name;
    if (r === 0) name = a === 0 ? 'unison' : (oct === 1 ? 'octave' : `${oct} octaves`);
    else name = (oct ? 'octave + ' : '') + INT_NAMES[r];
    return { name, dir: d > 0 ? 'above you' : (d < 0 ? 'below you' : 'with you') };
  }

  /* ---------------- Undo / redo of UI edits ---------------- */
  const undoStack = [], redoStack = [];
  let actionSnap = null;
  function beginAction() { if (!actionSnap) actionSnap = state.slice(); }
  function commitAction() {
    if (!actionSnap) return;
    const ids = [], from = [], to = [];
    for (let i = 0; i < N_PARAMS; i++) {
      if (Math.abs(state[i] - actionSnap[i]) > 1e-6) { ids.push(i); from.push(actionSnap[i]); to.push(state[i]); }
    }
    actionSnap = null;
    if (!ids.length) return;
    undoStack.push({ ids, from, to });
    if (undoStack.length > 100) undoStack.shift();
    redoStack.length = 0;
    updateUndoButtons();
  }
  function updateUndoButtons() {
    $('btnUndo').disabled = !undoStack.length;
    $('btnRedo').disabled = !redoStack.length;
  }
  function undo() {
    const a = undoStack.pop(); if (!a) return;
    applyValues(a.ids, a.from);
    redoStack.push(a); updateUndoButtons();
  }
  function redo() {
    const a = redoStack.pop(); if (!a) return;
    applyValues(a.ids, a.to);
    undoStack.push(a); updateUndoButtons();
  }

  /* ---------------- Parameter plumbing ---------------- */
  function setParam(id, val, emit = true) {
    val = clampId(id, val);
    state[id] = val;
    if (emit) post({ type: 'param', id, value: val });
    updateControl(id);
    markDirtyCheck();
  }
  /* A single discrete user edit: begin/end gesture + undo entry */
  function userSet(id, val) {
    beginAction();
    post({ type: 'paramBegin', id });
    setParam(id, val, true);
    post({ type: 'paramEnd', id });
    commitAction();
  }
  /* Bulk change through the normal per-param gesture path (preset, undo, A/B) */
  function applyValues(ids, vals) {
    const outIds = [], outVals = [];
    ids.forEach((id, i) => {
      const v = vals[i];
      if (id < 0 || id >= N_PARAMS || typeof v !== 'number' || !isFinite(v)) return;
      state[id] = clampId(id, v);
      outIds.push(id); outVals.push(state[id]);
    });
    if (soloVoice >= 0) { preSoloMask = null; soloVoice = -1; }
    post({ type: 'setParams', ids: outIds, values: outVals });
    refreshAllControls();
  }
  function applyAll(values) {
    const ids = [], vals = [];
    for (let i = 0; i < N_PARAMS; i++) {
      const v = values[i];
      if (typeof v === 'number' && isFinite(v)) { ids.push(i); vals.push(v); }
    }
    applyValues(ids, vals);
  }

  /* ---------------- Knobs ---------------- */
  function createKnob(id, color = '#53e3d3', size = 38) {
    const m = META[id];
    const el = document.createElement('div');
    el.className = 'hh-knob';
    el.dataset.pid = id;
    el.tabIndex = 0;
    el.setAttribute('role', 'slider');
    el.setAttribute('aria-label', m.label);
    el.setAttribute('aria-valuemin', String(m.min));
    el.setAttribute('aria-valuemax', String(m.max));
    const tip = TIPS[id] || VOICE_TIPS[(id - P.V1_ON) % 7];
    if (tip) el.dataset.tip = tip;
    el.innerHTML = `
      <svg width="${size}" height="${size}" viewBox="0 0 40 40" aria-hidden="true">
        <circle cx="20" cy="20" r="15" fill="#0d1017" stroke="#262e40" stroke-width="2.5"/>
        <path class="k-arc" fill="none" stroke="${color}" stroke-width="2.6" stroke-linecap="round"/>
        <line class="k-ptr" x1="20" y1="20" x2="20" y2="8" stroke="#eef2f8" stroke-width="2" stroke-linecap="round"/>
      </svg>
      <div class="hh-knob-label">${m.label}</div>
      <div class="hh-knob-val">--</div>
    `;
    let dragging = false, startY = 0, startVal = 0;
    el.addEventListener('pointerdown', (e) => {
      dragging = true; startY = e.clientY; startVal = state[id];
      el.setPointerCapture(e.pointerId);
      hideTip(true);
      beginAction();
      post({ type: 'paramBegin', id });
    });
    el.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      const sens = e.shiftKey ? 450 : 140;
      const delta = (startY - e.clientY) / sens;
      const nv = m.min + Math.max(0, Math.min(1, (startVal - m.min) / (m.max - m.min) + delta)) * (m.max - m.min);
      setParam(id, nv, true);
    });
    const endDrag = () => {
      if (dragging) { dragging = false; post({ type: 'paramEnd', id }); commitAction(); }
    };
    el.addEventListener('pointerup', endDrag);
    el.addEventListener('pointercancel', endDrag);
    el.addEventListener('keydown', (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      const range = m.max - m.min;
      const step = range * (e.shiftKey ? 0.002 : 0.01);
      const cur = state[id] ?? m.def;
      let nv;
      switch (e.key) {
        case 'ArrowUp': case 'ArrowRight': nv = cur + step; break;
        case 'ArrowDown': case 'ArrowLeft': nv = cur - step; break;
        case 'PageUp': nv = cur + step * 10; break;
        case 'PageDown': nv = cur - step * 10; break;
        case 'Home': nv = m.min; break;
        case 'End': nv = m.max; break;
        default: return;
      }
      e.preventDefault();
      userSet(id, nv);
    });
    el.addEventListener('dblclick', () => userSet(id, m.def));
    if (!knobs.has(id)) knobs.set(id, []);
    knobs.get(id).push({ el, m });
    return el;
  }

  function updateKnobVisual(id) {
    const list = knobs.get(id);
    if (!list) return;
    list.forEach(({ el, m }) => {
      const v = state[id] ?? m.def;
      const norm = Math.max(0, Math.min(1, (v - m.min) / (m.max - m.min)));
      const startA = -225 * Math.PI / 180;
      const endA = startA + norm * 270 * Math.PI / 180;
      const r = 15, cx = 20, cy = 20;
      const x0 = cx + r * Math.cos(startA), y0 = cy + r * Math.sin(startA);
      const x1 = cx + r * Math.cos(endA),   y1 = cy + r * Math.sin(endA);
      const large = (endA - startA) > Math.PI ? 1 : 0;
      el.querySelector('.k-arc').setAttribute('d', norm > 0.005 ? `M ${x0.toFixed(1)} ${y0.toFixed(1)} A ${r} ${r} 0 ${large} 1 ${x1.toFixed(1)} ${y1.toFixed(1)}` : '');
      const ptr = el.querySelector('.k-ptr');
      ptr.setAttribute('x2', (cx + 11 * Math.cos(endA)).toFixed(1));
      ptr.setAttribute('y2', (cy + 11 * Math.sin(endA)).toFixed(1));
      el.querySelector('.hh-knob-val').textContent = m.fmt(v);
      el.setAttribute('aria-valuenow', String(+v.toFixed(4)));
      el.setAttribute('aria-valuetext', m.fmt(v));
    });
  }

  function endSolo() {
    preSoloMask = null; soloVoice = -1;
    updateSoloBadges();
  }
  function updateSoloBadges() {
    for (let i = 0; i < 4; i++) $(`vSolo${i}`)?.classList.toggle('active', soloVoice === i);
  }

  /* ---------------- Build ---------------- */
  function buildUI() {
    const mk = $('masterKnobs');
    mk.appendChild(createKnob(P.LEAD_LEVEL, '#53e3d3', 38));
    mk.appendChild(createKnob(P.HARM_LEVEL, '#f5b951', 38));
    mk.appendChild(createKnob(P.OUTPUT_GAIN, '#eef2f8', 38));
    $('arrangerKnob').appendChild(createKnob(P.VOICE_LEADING, '#f5b951', 30));

    const vg = $('voicesGrid');
    for (let v = 0; v < 4; v++) {
      const base = P.V1_ON + v * 7;
      const card = document.createElement('div');
      card.className = 'hh-voice-card';
      card.id = `voiceCard${v}`;
      card.style.setProperty('--vcolor', VOICE_COLORS[v]);
      card.innerHTML = `
        <div class="hh-voice-top">
          <div class="hh-voice-title-wrap">
            <button class="hh-power-btn on" id="vPower${v}" data-tip="${VOICE_TIPS[0]}" aria-label="Voice ${v+1} on/off">${v+1}</button>
            <span class="hh-voice-name">VOICE ${v+1}</span>
          </div>
          <span class="hh-voice-note" id="vNote${v}" data-tip="The note this voice is singing right now.">--</span>
        </div>
        <select class="hh-select hh-voice-int" id="vInt${v}" aria-label="Voice ${v+1} Interval" data-tip="${VOICE_TIPS[1]}">
          ${INTERVALS.map((nm, idx) => `<option value="${idx}">${nm}</option>`).join('')}
        </select>
        <div class="hh-voice-now" data-tip="What this voice is singing right now, measured from your note.">
          <span class="hh-vn-int" id="vNowInt${v}">--</span>
          <span class="hh-vn-sub" id="vNowSub${v}">waiting for your voice</span>
        </div>
        <div class="hh-voice-knobs" id="vKnobs${v}"></div>
        <div class="hh-voice-meter-bar" data-tip="Level of this harmony voice."><div class="hh-voice-meter-fill" id="vMeter${v}"></div></div>
      `;
      vg.appendChild(card);

      card.querySelector(`#vPower${v}`).addEventListener('click', () => {
        endSolo();
        userSet(base, state[base] >= 0.5 ? 0 : 1);
      });
      card.querySelector(`#vInt${v}`).addEventListener('change', (e) => userSet(base + 1, parseInt(e.target.value, 10)));
      const vk = card.querySelector(`#vKnobs${v}`);
      [2, 3, 4, 5, 6].forEach(off => vk.appendChild(createKnob(base + off, VOICE_COLORS[v], 32)));
      const sm = document.createElement('div');
      sm.className = 'hh-voice-sm';
      sm.innerHTML = `
        <button class="hh-sm-btn solo" id="vSolo${v}" data-tip="Hear only this harmony voice; click again to bring the others back.">SOLO</button>
        <button class="hh-sm-btn mute" id="vMute${v}" data-tip="Silence this harmony voice.">MUTE</button>
      `;
      vk.appendChild(sm);
      sm.querySelector(`#vMute${v}`).addEventListener('click', () => {
        endSolo();
        userSet(base, state[base] >= 0.5 ? 0 : 1);
      });
      sm.querySelector(`#vSolo${v}`).addEventListener('click', () => {
        beginAction();
        const ids = [0, 1, 2, 3].map(i => P.V1_ON + i * 7);
        let vals, newMask, newSolo;
        if (soloVoice === v) { vals = preSoloMask; newMask = null; newSolo = -1; }
        else {
          newMask = soloVoice < 0 ? ids.map(id => state[id] >= 0.5 ? 1 : 0) : preSoloMask;
          vals = ids.map((id, i) => i === v ? 1 : 0); newSolo = v;
        }
        applyValues(ids, vals); // clears solo state; restore the new one below
        preSoloMask = newMask; soloVoice = newSolo;
        commitAction();
        updateSoloBadges();
      });
    }

    const hk = $('humanKnobs');
    [P.HUMANIZE, P.PITCH_DRIFT, P.TIME_SPREAD, P.VIB_DEPTH, P.VIB_RATE,
     P.CONSONANT_BYPASS, P.CHOIR_UNISON, P.GLIDE_MS, P.PRISM_SNAP,
     P.VOCODER_EXPR, P.VOCODER_SYNTH, P.VOCODER_RELEASE].forEach(id => {
      hk.appendChild(createKnob(id, id === P.PRISM_SNAP || id >= P.VOCODER_EXPR ? '#a78bfa' : '#f5b951', 36));
    });

    const fk = $('fxKnobs');
    [P.LEAD_COMP, P.LEAD_AIR, P.TAPE_GRIT, P.HARM_WIDTH, P.HARM_WARMTH, P.HARM_TUCK,
     P.REVERB_MIX, P.REVERB_SIZE, P.REVERB_HARM_SEND,
     P.DELAY_MIX, P.DELAY_MS, P.DELAY_FB, P.DELAY_DUCK].forEach(id => {
      fk.appendChild(createKnob(id, id >= P.REVERB_MIX ? '#53e3d3' : '#f5b951', 36));
    });

    const bc = $('brainControls');
    bc.innerHTML = `
      <div class="hh-brain-selects">
        <div class="hh-field" id="keyField">
          <label for="keySelect">Musical Key</label>
          <select id="keySelect" class="hh-select" data-tip="${TIPS[P.KEY]}">${KEYS.map((k,i)=>`<option value="${i}">${k}</option>`).join('')}</select>
        </div>
        <div class="hh-field" id="scaleField">
          <label for="scaleSelect">Scale Type</label>
          <select id="scaleSelect" class="hh-select" data-tip="${TIPS[P.SCALE]}">${SCALES.map((s,i)=>`<option value="${i}">${s}</option>`).join('')}</select>
        </div>
      </div>
      <div class="hh-knob-row" id="brainKnobs"></div>
    `;
    bc.querySelector('#keySelect').addEventListener('change', e => userSet(P.KEY, parseInt(e.target.value, 10)));
    bc.querySelector('#scaleSelect').addEventListener('change', e => userSet(P.SCALE, parseInt(e.target.value, 10)));
    const bk = bc.querySelector('#brainKnobs');
    [P.SC_SENS, P.SC_SMOOTH, P.BASS_WEIGHT, P.GLIDE_MS, P.VOICE_LEADING].forEach(id => bk.appendChild(createKnob(id, '#53e3d3', 38)));

    document.querySelectorAll('.hh-mode-btn').forEach(btn => {
      btn.addEventListener('click', () => userSet(P.MODE, parseInt(btn.dataset.mode, 10)));
    });

    document.querySelectorAll('.hh-tab').forEach(tab => {
      tab.addEventListener('click', () => {
        document.querySelectorAll('.hh-tab').forEach(t => t.classList.remove('active'));
        document.querySelectorAll('.hh-deck-panel').forEach(p => p.classList.remove('active'));
        tab.classList.add('active');
        $('panel-' + tab.dataset.tab).classList.add('active');
        updateModeUI();
      });
    });

    $('btnAB').addEventListener('click', () => {
      if (!stateB) stateB = state.slice();
      const tmp = state.slice();
      const target = stateB.slice();
      stateB = tmp;
      slotIsB = !slotIsB;
      const btn = $('btnAB');
      btn.textContent = slotIsB ? 'B' : 'A';
      btn.classList.toggle('active', slotIsB);
      applyAll(target);
    });
    $('btnReset').addEventListener('click', () => {
      const vals = builtinPresets[0] && builtinPresets[0].values;
      if (vals) {
        beginAction(); applyAll(vals); commitAction();
        currentKey = 'b:' + builtinPresets[0].name; currentValues = state.slice();
        updatePresetHeader();
      } else {
        post({ type: 'reset' });
      }
    });
    $('btnHold').addEventListener('click', toggleHold);
    $('btnUndo').addEventListener('click', undo);
    $('btnRedo').addEventListener('click', redo);
    $('btnHelp').addEventListener('click', () => toggleHelp());
    $('btnHelpClose').addEventListener('click', () => toggleHelp(false));
    $('helpOverlay').addEventListener('pointerdown', (e) => { if (e.target === $('helpOverlay')) toggleHelp(false); });

    buildMiniPiano();
    buildPresetBrowser();
  }

  function toggleHold() { userSet(P.HOLD, state[P.HOLD] >= 0.5 ? 0 : 1); }

  /* ---------------- Help overlay ---------------- */
  function renderHelp() {
    const m = Math.round(state[P.MODE]);
    const [title, steps] = HELP[m] || HELP[0];
    $('helpTitle').textContent = title;
    $('helpSteps').innerHTML = steps.map(s => `<li>${s}</li>`).join('');
  }
  function toggleHelp(force) {
    const ov = $('helpOverlay');
    const show = force === undefined ? ov.hidden : force;
    if (show) { toggleBrowser(false); renderHelp(); }
    ov.hidden = !show;
    $('btnHelp').setAttribute('aria-expanded', String(show));
    if (show) $('btnHelpClose').focus();
  }

  /* ---------------- Mini piano ---------------- */
  function uiNoteOn(k) {
    if (uiHeldKeys.has(k)) return;
    uiHeldKeys.add(k);
    everHeld = true;
    document.querySelector(`#miniPiano [data-midi="${k}"]`)?.classList.add('held');
    post({ type: 'noteOn', key: k, vel: 0.9 });
  }
  function uiNoteOff(k) {
    if (!uiHeldKeys.has(k)) return;
    uiHeldKeys.delete(k);
    post({ type: 'noteOff', key: k });
    if (!lastMidiHeld.has(k)) document.querySelector(`#miniPiano [data-midi="${k}"]`)?.classList.remove('held');
  }
  function releaseAllUiKeys() { Array.from(uiHeldKeys).forEach(uiNoteOff); }
  window.addEventListener('blur', releaseAllUiKeys);
  document.addEventListener('visibilitychange', () => { if (document.hidden) releaseAllUiKeys(); });

  function buildMiniPiano() {
    const piano = $('miniPiano');
    piano.dataset.tip = 'Click keys to try MIDI Chord or Vocoder MIDI mode without a keyboard.';
    const isBlack = [0,1,0,1,0,0,1,0,1,0,1,0];
    let whiteCount = 0;
    for (let k = 48; k <= 71; k++) if (!isBlack[k % 12]) whiteCount++;
    let wIdx = 0;
    for (let k = 48; k <= 71; k++) {
      const blk = isBlack[k % 12];
      const el = document.createElement('div');
      el.dataset.midi = k;
      if (!blk) { el.className = 'hh-key-w'; wIdx++; }
      else {
        el.className = 'hh-key-b';
        el.style.left = (((wIdx - 0.35) / whiteCount) * 100).toFixed(2) + '%';
      }
      el.addEventListener('pointerdown', (e) => { e.preventDefault(); uiNoteOn(k); });
      el.addEventListener('pointerup', () => uiNoteOff(k));
      el.addEventListener('pointercancel', () => uiNoteOff(k));
      el.addEventListener('pointerleave', () => uiNoteOff(k));
      piano.appendChild(el);
    }
  }

  /* ---------------- Preset browser ---------------- */
  const keyOf = (p) => (p.user ? 'u:' : 'b:') + p.name;
  function allPresets() {
    return builtinPresets.map(p => Object.assign({ user: false }, p))
      .concat(userPresets.map(p => Object.assign({ user: true }, p)));
  }
  function filteredPresets() {
    const q = browserQuery.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return allPresets().filter(p => {
      if (browserCat === 'Favorites' && !favorites.has(keyOf(p))) return false;
      if (browserCat === 'User' && !p.user) return false;
      if (browserCat !== 'All' && browserCat !== 'Favorites' && browserCat !== 'User' && p.category !== browserCat) return false;
      if (!q.length) return true;
      const hay = (p.name + ' ' + (p.category || '') + ' ' + (p.desc || '')).toLowerCase();
      return q.every(t => hay.includes(t));
    });
  }
  function findPreset(key) { return allPresets().find(p => keyOf(p) === key); }

  function loadPreset(p, record = true) {
    if (!p) return;
    $('presetDesc').textContent = p.desc || '';
    if (p.values) {
      if (record) beginAction();
      const vals = p.values.slice(0, N_PARAMS);
      // Older user presets may lack newer params: fall back to defaults
      for (let i = 0; i < N_PARAMS; i++) if (typeof vals[i] !== 'number' || !isFinite(vals[i])) vals[i] = DEFAULTS[i];
      applyAll(vals);
      if (record) commitAction();
    }
    currentKey = keyOf(p);
    currentValues = state.slice();
    updatePresetHeader();
    renderPresetList();
  }
  function stepPreset(dir) {
    const list = filteredPresets();
    if (!list.length) return;
    let i = list.findIndex(p => keyOf(p) === currentKey);
    i = i < 0 ? (dir > 0 ? 0 : list.length - 1) : (i + dir + list.length) % list.length;
    loadPreset(list[i]);
    scrollCurrentIntoView();
  }

  let dirtyQueued = false;
  function markDirtyCheck() {
    if (dirtyQueued) return;
    dirtyQueued = true;
    requestAnimationFrame(() => { dirtyQueued = false; updatePresetHeader(); });
  }
  function isDirty() {
    if (!currentValues) return false;
    for (let i = 0; i < N_PARAMS; i++) {
      if (i === P.HOLD) continue; // Hold is a performance switch, not a sound change
      if (Math.abs(state[i] - currentValues[i]) > 1e-3) return true;
    }
    return false;
  }
  let sentPresetKey = null, nameValuesPending = false;
  function updatePresetHeader() {
    const p = currentKey ? findPreset(currentKey) : null;
    // the plug-in saves the name with the song; wait until it has told us the saved one (null = not yet)
    if (sentPresetKey !== null && (currentKey || '') !== sentPresetKey) {
      sentPresetKey = currentKey || '';
      post({ type: 'presetName', key: sentPresetKey });
    }
    $('presetNameText').textContent = p ? p.name : (currentKey ? currentKey.slice(2) : 'No preset');
    $('presetName').classList.toggle('dirty', isDirty());
    const fav = !!(currentKey && favorites.has(currentKey));
    $('btnFav').setAttribute('aria-pressed', String(fav));
  }

  function buildPresetBrowser() {
    $('presetName').addEventListener('click', () => toggleBrowser());
    $('btnBrowserClose').addEventListener('click', () => toggleBrowser(false));
    $('btnPrevPreset').addEventListener('click', () => stepPreset(-1));
    $('btnNextPreset').addEventListener('click', () => stepPreset(1));
    $('btnFav').addEventListener('click', () => { if (currentKey) toggleFavorite(currentKey); });
    $('btnSavePreset').addEventListener('click', () => {
      toggleBrowser(true);
      const nm = $('saveName');
      const cur = currentKey ? findPreset(currentKey) : null;
      if (!nm.value) nm.value = cur && cur.user ? cur.name : '';
      updateSaveButton();
      nm.focus(); nm.select();
    });
    const search = $('presetSearch');
    search.addEventListener('input', () => { browserQuery = search.value; renderPresetList(); });
    search.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); stepPreset(e.key === 'ArrowDown' ? 1 : -1); }
      else if (e.key === 'Enter') { e.preventDefault(); toggleBrowser(false); }
    });
    const nm = $('saveName');
    nm.addEventListener('input', updateSaveButton);
    nm.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); saveCurrent(); } });
    $('btnSaveConfirm').addEventListener('click', saveCurrent);
    document.addEventListener('pointerdown', (e) => {
      const br = $('presetBrowser');
      if (br.hidden) return;
      if (br.contains(e.target) || e.target.closest('#presetName, #btnSavePreset, #btnPrevPreset, #btnNextPreset, #btnFav')) return;
      toggleBrowser(false);
    });
    renderCategoryChips();
    renderPresetList();
    updatePresetHeader();
  }
  function toggleBrowser(force) {
    const br = $('presetBrowser');
    const show = force === undefined ? br.hidden : force;
    br.hidden = !show;
    $('presetName').setAttribute('aria-expanded', String(show));
    if (show) {
      toggleHelp(false);
      renderCategoryChips(); renderPresetList(); setBrowserMsg('');
      $('presetSearch').focus();
      scrollCurrentIntoView();
    }
  }
  function renderCategoryChips() {
    const cats = ['All', 'Favorites', 'User', ...new Set(builtinPresets.map(p => p.category).filter(Boolean))];
    if (!cats.includes(browserCat)) browserCat = 'All';
    const row = $('catChips');
    row.innerHTML = cats.map(c => `<button class="hh-chip${c === browserCat ? ' active' : ''}" role="tab" aria-selected="${c === browserCat}" data-cat="${esc(c)}">${c === 'Favorites' ? '&#9733; Favorites' : esc(c)}</button>`).join('');
    row.querySelectorAll('.hh-chip').forEach(ch => ch.addEventListener('click', () => {
      browserCat = ch.dataset.cat; renderCategoryChips(); renderPresetList();
    }));
  }
  const STAR_SVG = '<svg width="13" height="13" viewBox="0 0 24 24"><path d="M12 2.8l2.8 5.9 6.4.8-4.7 4.4 1.2 6.4L12 17.2l-5.7 3.1 1.2-6.4L2.8 9.5l6.4-.8z" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>';
  let rowMode = null; // { key, kind: 'rename' | 'delete' }
  function renderPresetList() {
    const list = $('presetList');
    if (!list) return;
    const items = filteredPresets();
    if (!items.length) {
      const why = browserCat === 'Favorites' ? 'No favorites yet. Click a star to add one.'
        : browserCat === 'User' && !browserQuery ? 'No user presets yet. Name your settings below and click Save.'
        : 'No presets match your search.';
      list.innerHTML = `<div class="hh-preset-empty">${why}</div>`;
      return;
    }
    list.innerHTML = '';
    items.forEach(p => {
      const key = keyOf(p);
      const row = document.createElement('div');
      row.className = 'hh-preset-row' + (key === currentKey ? ' current' : '');
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', String(key === currentKey));
      row.dataset.key = key;
      if (p.desc) row.dataset.tip = p.desc;
      const fav = favorites.has(key);
      if (rowMode && rowMode.key === key && rowMode.kind === 'rename') {
        row.innerHTML = `<input class="hh-input" type="text" maxlength="60" value="${esc(p.name)}" aria-label="New name" spellcheck="false" />
          <button class="hh-pr-act" data-act="ok">Rename</button><button class="hh-pr-act" data-act="cancel">Cancel</button>`;
        const inp = row.querySelector('input');
        const done = (ok) => {
          const to = inp.value.trim();
          rowMode = null;
          if (ok && to && to !== p.name) renameUserPreset(p.name, to);
          else renderPresetList();
        };
        inp.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') { e.preventDefault(); done(true); }
          else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(false); }
        });
        row.querySelector('[data-act="ok"]').addEventListener('click', () => done(true));
        row.querySelector('[data-act="cancel"]').addEventListener('click', () => done(false));
        list.appendChild(row);
        setTimeout(() => { inp.focus(); inp.select(); }, 0);
        return;
      }
      if (rowMode && rowMode.key === key && rowMode.kind === 'delete') {
        row.innerHTML = `<span class="hh-pr-name">Delete "${esc(p.name)}"?</span>
          <button class="hh-pr-act danger" data-act="ok">Delete</button><button class="hh-pr-act" data-act="cancel">Cancel</button>`;
        row.querySelector('[data-act="ok"]').addEventListener('click', (e) => { e.stopPropagation(); rowMode = null; deleteUserPreset(p.name); });
        row.querySelector('[data-act="cancel"]').addEventListener('click', (e) => { e.stopPropagation(); rowMode = null; renderPresetList(); });
        list.appendChild(row);
        return;
      }
      const pcNum = p.user || !HAS_BRIDGE ? -1 : builtinPresets.findIndex(b => b.name === p.name);
      row.innerHTML = `<button class="hh-pr-star${fav ? ' on' : ''}" aria-label="${fav ? 'Remove from' : 'Add to'} favorites" aria-pressed="${fav}">${STAR_SVG}</button>
        <span class="hh-pr-name">${esc(p.name)}</span>
        <span class="hh-pr-cat${p.user ? ' user' : ''}">${esc(p.user ? 'User' : (p.category || ''))}</span>
        ${pcNum >= 0 ? `<span class="hh-pr-pc" data-tip="Send MIDI Program Change ${pcNum} from a foot controller or MIDI track to load this preset during a show (CLAP hosts).">PC ${pcNum}</span>` : ''}
        ${p.user ? `<button class="hh-pr-act" data-act="overwrite" data-tip="Replace this preset with the current settings.">Update</button>
        <button class="hh-pr-act" data-act="rename" data-tip="Give this preset a new name.">Rename</button>
        <button class="hh-pr-act danger" data-act="delete" data-tip="Delete this preset from your computer.">Delete</button>` : ''}`;
      row.querySelector('.hh-pr-star').addEventListener('click', (e) => { e.stopPropagation(); toggleFavorite(key); });
      row.querySelectorAll('.hh-pr-act').forEach(b => b.addEventListener('click', (e) => {
        e.stopPropagation();
        const act = b.dataset.act;
        if (act === 'overwrite') writeUserPreset(p.name, true, p.desc);
        else { rowMode = { key, kind: act }; renderPresetList(); }
      }));
      row.addEventListener('click', () => loadPreset(p));
      list.appendChild(row);
    });
  }
  function scrollCurrentIntoView() {
    const row = document.querySelector('#presetList .hh-preset-row.current');
    if (row && !$('presetBrowser').hidden) row.scrollIntoView({ block: 'nearest' });
  }
  function setBrowserMsg(t, err = false) {
    const el = $('browserMsg');
    el.textContent = t || '';
    el.classList.toggle('err', !!err);
  }
  function updateSaveButton() {
    const name = $('saveName').value.trim();
    const exists = userPresets.some(p => p.name.toLowerCase() === name.toLowerCase());
    const btn = $('btnSaveConfirm');
    btn.textContent = exists ? 'Overwrite' : 'Save';
    btn.disabled = !name;
  }
  function toggleFavorite(key) {
    if (favorites.has(key)) favorites.delete(key); else favorites.add(key);
    persistFavorites();
    updatePresetHeader();
    renderPresetList();
  }

  /* User preset storage: JSON files via the native bridge (Application Support/HypnoHarmony/Presets);
   * localStorage only in the standalone browser preview. */
  const LS_PRESETS = 'hh.userPresets', LS_FAVS = 'hh.favorites';
  function lsGet(k, d) { try { const v = JSON.parse(localStorage.getItem(k)); return v == null ? d : v; } catch (e) { return d; } }
  function lsSet(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* preview only */ } }
  function persistFavorites() {
    const list = Array.from(favorites);
    if (HAS_BRIDGE) post({ type: 'saveFavorites', list }); else lsSet(LS_FAVS, list);
  }
  function saveCurrent() {
    const name = $('saveName').value.trim();
    if (!name) { setBrowserMsg('Please type a preset name.', true); return; }
    const existing = userPresets.find(p => p.name.toLowerCase() === name.toLowerCase());
    writeUserPreset(existing ? existing.name : name, !!existing, existing ? existing.desc : '');
  }
  function writeUserPreset(name, overwrite, desc) {
    const values = state.slice(0, N_PARAMS);
    values[P.HOLD] = 0; // never save a preset that loads frozen
    pendingSave = { name, values };
    if (HAS_BRIDGE) {
      post({ type: 'saveUserPreset', name, category: 'User', desc: desc || '', values, overwrite: !!overwrite });
    } else {
      const list = lsGet(LS_PRESETS, []).filter(p => p.name !== name);
      list.push({ name, category: 'User', desc: desc || '', values });
      list.sort((a, b) => a.name.localeCompare(b.name));
      lsSet(LS_PRESETS, list);
      receiveUserPresets({ presets: list, favorites: Array.from(favorites) });
    }
  }
  function renameUserPreset(from, to) {
    const oldKey = 'u:' + from, newKey = 'u:' + to;
    if (userPresets.some(p => p.name.toLowerCase() === to.toLowerCase() && p.name !== from)) {
      setBrowserMsg('A preset with that name already exists.', true); renderPresetList(); return;
    }
    if (favorites.has(oldKey)) { favorites.delete(oldKey); favorites.add(newKey); persistFavorites(); }
    if (currentKey === oldKey) currentKey = newKey;
    if (HAS_BRIDGE) post({ type: 'renameUserPreset', from, to });
    else {
      const list = lsGet(LS_PRESETS, []).map(p => p.name === from ? Object.assign({}, p, { name: to }) : p);
      lsSet(LS_PRESETS, list);
      receiveUserPresets({ presets: list, favorites: Array.from(favorites) });
    }
    setBrowserMsg(`Renamed to "${to}".`);
  }
  function deleteUserPreset(name) {
    const key = 'u:' + name;
    if (favorites.delete(key)) persistFavorites();
    if (currentKey === key) { currentKey = null; currentValues = null; }
    if (HAS_BRIDGE) post({ type: 'deleteUserPreset', name });
    else {
      lsSet(LS_PRESETS, lsGet(LS_PRESETS, []).filter(p => p.name !== name));
      receiveUserPresets({ presets: lsGet(LS_PRESETS, []), favorites: Array.from(favorites) });
    }
    setBrowserMsg(`Deleted "${name}".`);
  }
  function receiveUserPresets(payload) {
    if (!payload) return;
    if (Array.isArray(payload.presets)) {
      userPresets = payload.presets.filter(p => p && typeof p.name === 'string' && Array.isArray(p.values))
        .map(p => ({ name: p.name, category: 'User', desc: p.desc || '', values: p.values.map(v => typeof v === 'number' ? v : NaN) }));
    }
    if (Array.isArray(payload.favorites)) favorites = new Set(payload.favorites.filter(f => typeof f === 'string'));
    if (nameValuesPending && currentKey) {
      const p = findPreset(currentKey);
      if (p && Array.isArray(p.values)) {
        nameValuesPending = false;
        currentValues = p.values.slice(0, N_PARAMS).map((v, i) => (typeof v === 'number' && isFinite(v)) ? v : DEFAULTS[i]);
        $('presetDesc').textContent = p.desc || 'Your preset';
      }
    }
    if (payload.error) { setBrowserMsg(payload.error, true); pendingSave = null; }
    else if (pendingSave) {
      currentKey = 'u:' + pendingSave.name;
      currentValues = pendingSave.values.slice();
      const p = findPreset(currentKey);
      if (p) $('presetDesc').textContent = p.desc || 'Your preset';
      setBrowserMsg(`Saved "${pendingSave.name}" to your User presets.`);
      $('saveName').value = '';
      pendingSave = null;
    }
    updateSaveButton();
    updatePresetHeader();
    renderCategoryChips();
    renderPresetList();
  }

  /* ---------------- Control sync ---------------- */
  function updateControl(id) {
    if (knobs.has(id)) updateKnobVisual(id);
    if (id === P.MODE) {
      const m = Math.round(state[P.MODE]);
      document.querySelectorAll('.hh-mode-btn').forEach(b => {
        const on = parseInt(b.dataset.mode, 10) === m;
        b.classList.toggle('active', on);
        b.setAttribute('aria-selected', String(on));
      });
      updateModeUI();
    }
    if (id === P.KEY) { const el = $('keySelect'); if (el) el.value = Math.round(state[P.KEY]); }
    if (id === P.SCALE) { const el = $('scaleSelect'); if (el) el.value = Math.round(state[P.SCALE]); }
    if (id === P.HOLD) {
      const on = state[P.HOLD] >= 0.5;
      $('btnHold').setAttribute('aria-pressed', String(on));
      $('holdBadge').hidden = !on;
      $('vizWrap').classList.toggle('holding', on);
    }
    if (id >= P.V1_ON && id < P.V1_ON + 28) {
      const v = Math.floor((id - P.V1_ON) / 7);
      const off = (id - P.V1_ON) % 7;
      if (off === 0) {
        const on = state[id] >= 0.5;
        $(`voiceCard${v}`)?.classList.toggle('off', !on);
        $(`vPower${v}`)?.classList.toggle('on', on);
        $(`vMute${v}`)?.classList.toggle('active', !on);
        updateSoloBadges();
      } else if (off === 1) {
        const sel = $(`vInt${v}`);
        if (sel) sel.value = Math.round(state[id]);
      }
    }
  }

  let lastModeForHints = -1;
  function setNA(el, reason) {
    if (!el) return;
    el.classList.toggle('hh-na', !!reason);
    if (reason) el.dataset.na = reason; else delete el.dataset.na;
  }
  function updateModeUI() {
    const m = Math.round(state[P.MODE]);
    Object.keys(MODE_ONLY).forEach(k => {
      const [modes, why] = MODE_ONLY[k];
      const reason = modes.includes(m) ? null : why;
      (knobs.get(+k) || []).forEach(({ el }) => setNA(el, reason));
    });
    const keyWhy = MODE_ONLY[P.KEY][0].includes(m) ? null : MODE_ONLY[P.KEY][1];
    setNA($('keyField'), keyWhy); setNA($('keySelect'), keyWhy);
    setNA($('scaleField'), keyWhy); setNA($('scaleSelect'), keyWhy);
    for (let v = 0; v < 4; v++) {
      const sel = $(`vInt${v}`);
      if (!sel) continue;
      sel.disabled = (m === 3);
      setNA(sel, m === 3 ? 'In Vocoder MIDI mode the MIDI notes you hold choose each voice\'s note.' : null);
    }
    setNA(document.querySelector('.hh-piano-wrap'), (m === 2 || m === 3) ? null : 'The keyboard plays harmonies in MIDI Chord and Vocoder MIDI modes.');
    // Short visible reason in the deck header for the panel you're looking at
    const panel = document.querySelector('.hh-deck-panel.active');
    const hint = $('deckHint');
    const dimmed = panel ? Array.from(panel.querySelectorAll('.hh-knob.hh-na, .hh-field.hh-na, .hh-piano-wrap.hh-na')) : [];
    if (dimmed.length) {
      hint.textContent = `Dimmed controls do nothing in ${MODE_NAMES[m]} mode · hover for why`;
      hint.classList.add('hh-na-note');
    } else {
      hint.textContent = 'Drag knobs up/down · Double-click to reset · Shift for fine tune';
      hint.classList.remove('hh-na-note');
    }
    if (m !== lastModeForHints) { lastModeForHints = m; everHeld = false; scQuietSince = 0; $('statusHint').hidden = true; }
    if (!$('helpOverlay').hidden) renderHelp();
  }

  function refreshAllControls() {
    if (soloVoice >= 0) { preSoloMask = null; soloVoice = -1; }
    for (let i = 0; i < N_PARAMS; i++) updateControl(i);
    markDirtyCheck();
  }

  /* ---------------- Live view, meters & hints (drawn on requestAnimationFrame) ---------------- */
  let telDirty = false, haveTelemetry = false, everHeld = false, scQuietSince = 0;
  const meter = { in: 0, l: 0, r: 0 };
  const shown = { in: 0, l: 0, r: 0 };
  const peak = { in: [0, 0], l: [0, 0], r: [0, 0] }; // [level, time held]
  const dbNorm = (r) => Math.max(0, Math.min(1, (20 * Math.log10(Math.max(r, 1e-4)) + 54) / 54));
  let lastFrame = 0;
  const meterEls = {};

  function drawVisualizer() {
    const canvas = $('pitchCanvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    ctx.strokeStyle = 'rgba(255,255,255,0.05)';
    ctx.lineWidth = 1;
    for (let y = 18; y < H; y += 18) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
    const mapY = (m) => H - 10 - Math.max(0, Math.min(1, (m - 42) / 36)) * (H - 22);
    for (let v = 0; v < 4; v++) {
      ctx.strokeStyle = VOICE_COLORS[v];
      ctx.lineWidth = 1.7;
      ctx.globalAlpha = 0.78;
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < pitchHistory.length; i++) {
        const h = pitchHistory[i];
        const x = (i / (MAX_HIST - 1)) * W;
        if (h.vAct[v] && h.vMidi[v] > 24 && h.lead > 24) {
          const y = mapY(h.vMidi[v]);
          if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
        } else { started = false; }
      }
      ctx.stroke();
    }
    ctx.globalAlpha = 1.0;
    ctx.strokeStyle = '#eef2f8';
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    let started = false;
    for (let i = 0; i < pitchHistory.length; i++) {
      const h = pitchHistory[i];
      const x = (i / (MAX_HIST - 1)) * W;
      if (h.lead > 24) {
        const y = mapY(h.lead);
        if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
      } else { started = false; }
    }
    ctx.stroke();
  }

  function updateStatusHint(t, now) {
    const el = $('statusHint');
    if (!haveTelemetry) { el.hidden = true; return; }
    const m = Math.round(state[P.MODE]);
    let msg = '';
    if (m === 0) {
      if (t.scRms < 0.0015) { if (!scQuietSince) scQuietSince = now; }
      else scQuietSince = 0;
      if (scQuietSince && now - scQuietSince > 1500) msg = 'No sidechain signal — send your band or bass bus to HypnoHarmony\'s sidechain input';
    } else if (m === 2 || m === 3) {
      if ((t.midiHeld && t.midiHeld.length) || uiHeldKeys.size) everHeld = true;
      if (!everHeld) msg = 'No MIDI notes yet — play your keyboard or arm a MIDI track';
    }
    if (el.textContent !== msg) el.textContent = msg;
    el.hidden = !msg;
  }

  function frame(now) {
    const dt = lastFrame ? Math.min(0.1, (now - lastFrame) / 1000) : 0.016;
    lastFrame = now;
    if (telDirty) { telDirty = false; drawVisualizer(); }
    ['in', 'l', 'r'].forEach(k => {
      const target = dbNorm(meter[k]);
      // Instant attack, ~20 dB/s fall (54 dB scale)
      shown[k] = target >= shown[k] ? target : Math.max(target, shown[k] - dt * (20 / 54));
      const pk = peak[k];
      if (shown[k] >= pk[0]) { pk[0] = shown[k]; pk[1] = 0; }
      else { pk[1] += dt; if (pk[1] > 1.2) pk[0] = Math.max(shown[k], pk[0] - dt * (30 / 54)); }
      const e = meterEls[k];
      if (e) {
        e.fill.style.transform = `scaleY(${shown[k].toFixed(3)})`;
        e.peak.style.bottom = `calc(${(pk[0] * 100).toFixed(1)}% - 2px)`;
        e.peak.style.opacity = pk[0] > 0.01 ? '0.85' : '0';
      }
    });
    requestAnimationFrame(frame);
  }

  /* ---------------- Native bridge hooks ---------------- */
  window.__hhApplyState = (arr) => {
    if (!Array.isArray(arr)) return;
    for (let i = 0; i < Math.min(arr.length, N_PARAMS); i++) state[i] = arr[i];
    refreshAllControls();
    if (!currentKey && matchOpenPreset()) { renderPresetList(); updatePresetHeader(); }
    else updatePresetHeader();  // host automation, song load or Program Change: refresh the edited mark
  };
  /* Editor opened on an existing instance: show the preset whose settings match, if any
     (user presets first, then built-in; Harmony Hold is ignored) */
  function matchOpenPreset() {
    const same = p => Array.isArray(p.values) && p.values.length >= N_PARAMS - 2 &&
      p.values.every((v, i) => i >= N_PARAMS || i === P.HOLD || Math.abs(v - state[i]) < 2e-3);
    const u = userPresets.find(same), b = u ? null : builtinPresets.find(same);
    const m = u || b;
    if (!m) return false;
    currentKey = (u ? 'u:' : 'b:') + m.name; currentValues = state.slice();
    $('presetDesc').textContent = m.desc || '';
    return true;
  }
  window.__hhSetPresets = (list) => {
    if (!Array.isArray(list) || !list.length) return;
    builtinPresets = list;
    if (!currentKey) matchOpenPreset();
    renderCategoryChips(); renderPresetList(); updatePresetHeader();
  };
  /* Preset name saved with the song (sent on editor open and when the host loads a song) */
  window.__hhPresetName = (arr) => {
    const key = Array.isArray(arr) ? arr[0] : arr;
    if (typeof key !== 'string') return;
    sentPresetKey = key;
    if (!key) {
      currentKey = null; currentValues = null;
      matchOpenPreset();
    } else {
      currentKey = key;
      const p = findPreset(key);
      if (p && Array.isArray(p.values)) {
        currentValues = p.values.slice(0, N_PARAMS);
        for (let i = 0; i < N_PARAMS; i++) if (typeof currentValues[i] !== 'number' || !isFinite(currentValues[i])) currentValues[i] = DEFAULTS[i];
      } else {
        currentValues = state.slice();
        nameValuesPending = true;  // user presets not listed yet: compare once they arrive
      }
      $('presetDesc').textContent = (p && p.desc) || '';
    }
    renderPresetList(); updatePresetHeader();
  };
  window.__hhUserPresets = receiveUserPresets;
  window.__hhTelemetry = (t) => {
    if (!t) return;
    haveTelemetry = true;
    $('scLed').classList.toggle('on', t.scRms > 0.005 || (t.midiHeld && t.midiHeld.length > 0));
    $('chordText').textContent = t.chordRoot >= 0 ? `${KEYS[t.chordRoot]} ${QUALS[t.chordQual] || ''}` : '--';
    $('pitchText').textContent = midiToName(t.leadMidi);
    $('keyBadge').textContent = `Detected Key: ${KEYS[t.detKey] || 'Bb'} ${t.detScale ? 'Minor' : 'Major'}`;
    meter.in = t.leadRms || 0; meter.l = t.outL || 0; meter.r = t.outR || 0;
    for (let v = 0; v < 4; v++) {
      const mEl = $(`vMeter${v}`);
      if (mEl) mEl.style.width = (dbNorm(t.vRms[v]) * 100).toFixed(1) + '%';
      const nEl = $(`vNote${v}`);
      if (nEl) nEl.textContent = t.vAct[v] ? midiToName(t.vMidi[v]) : '--';
      const iEl = $(`vNowInt${v}`), sEl = $(`vNowSub${v}`);
      if (iEl && sEl) {
        const it = t.vAct[v] ? intervalText(t.vMidi[v], t.leadMidi) : null;
        const txt = it ? it.name : '--';
        const sub = it ? `${it.dir} \u00b7 ${midiToName(t.vMidi[v])}` : (state[P.V1_ON + v * 7] >= 0.5 ? 'waiting for your voice' : 'voice off');
        if (iEl.textContent !== txt) iEl.textContent = txt;
        if (sEl.textContent !== sub) sEl.textContent = sub;
      }
    }
    const heldSet = new Set(t.midiHeld || []);
    lastMidiHeld = heldSet;
    document.querySelectorAll('#miniPiano [data-midi]').forEach(el => {
      const k = parseInt(el.dataset.midi, 10);
      el.classList.toggle('held', heldSet.has(k) || uiHeldKeys.has(k));
    });
    updateStatusHint(t, performance.now());
    pitchHistory.push({ lead: t.leadMidi, vMidi: t.vMidi, vAct: t.vAct });
    if (pitchHistory.length > MAX_HIST) pitchHistory.shift();
    telDirty = true;
  };

  /* ---------------- Tooltips ---------------- */
  let tipTimer = 0, tipTarget = null, tipSuppressed = false;
  function hideTip(suppress) {
    clearTimeout(tipTimer); tipTimer = 0;
    $('tooltip').hidden = true;
    tipTarget = null;
    if (suppress) tipSuppressed = true;
  }
  function showTip(el) {
    const tt = $('tooltip');
    const na = el.dataset.na || el.closest('.hh-na')?.dataset.na;
    tt.innerHTML = esc(el.dataset.tip) + (na ? `<span class="tt-na">${esc(na)}</span>` : '');
    tt.hidden = false;
    const r = el.getBoundingClientRect();
    const tr = tt.getBoundingClientRect();
    let x = r.left + r.width / 2 - tr.width / 2;
    x = Math.max(6, Math.min(window.innerWidth - tr.width - 6, x));
    let y = r.bottom + 6;
    if (y + tr.height > window.innerHeight - 4) y = r.top - tr.height - 6;
    tt.style.left = x + 'px'; tt.style.top = Math.max(4, y) + 'px';
  }
  document.addEventListener('pointerover', (e) => {
    const el = e.target.closest && e.target.closest('[data-tip]');
    if (el === tipTarget) return;
    hideTip(false);
    if (!el || tipSuppressed) return;
    tipTarget = el;
    tipTimer = setTimeout(() => { if (tipTarget === el) showTip(el); }, 550);
  });
  document.addEventListener('pointerdown', () => hideTip(true), true);
  document.addEventListener('pointerup', () => { tipSuppressed = false; }, true);
  document.addEventListener('pointerleave', () => hideTip(false));

  /* ---------------- Keyboard shortcuts ---------------- */
  function inTextField(el) {
    if (!el) return false;
    if (el.isContentEditable) return true;
    if (el.tagName === 'TEXTAREA') return true;
    if (el.tagName === 'INPUT') return !['button', 'checkbox', 'radio', 'range'].includes((el.type || '').toLowerCase());
    return false;
  }
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (!$('helpOverlay').hidden) { toggleHelp(false); e.preventDefault(); return; }
      if (!$('presetBrowser').hidden) { toggleBrowser(false); $('presetName').focus(); e.preventDefault(); return; }
    }
    if (inTextField(document.activeElement)) return;
    const k = e.key.toLowerCase();
    if (e.metaKey && !e.ctrlKey && !e.altKey && k === 'z') {
      e.preventDefault();
      if (e.shiftKey) redo(); else undo();
      return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (k === 'h' && !e.repeat) { e.preventDefault(); toggleHold(); }
    else if (e.key === '?') { e.preventDefault(); toggleHelp(); }
  });

  /* ---------------- Start ---------------- */
  buildUI();
  ['in', 'l', 'r'].forEach(k => {
    const id = k === 'in' ? 'In' : (k === 'l' ? 'OutL' : 'OutR');
    meterEls[k] = { fill: $('meter' + id), peak: $('peak' + id) };
  });
  // Standalone browser preview: a 3-voice starting point (the plug-in pushes its real state right after)
  state[P.V1_ON + 1] = 12;
  state[P.V1_ON + 8] = 11;
  state[P.V1_ON + 14] = 1; state[P.V1_ON + 15] = 13;
  if (!HAS_BRIDGE) {
    builtinPresets[0].values = state.slice();
    const kb = DEFAULTS.slice(); kb[P.MODE] = 3;
    builtinPresets[1].values = kb;
    currentKey = 'b:' + builtinPresets[0].name; currentValues = state.slice();
    receiveUserPresets({ presets: lsGet(LS_PRESETS, []), favorites: lsGet(LS_FAVS, []) });
  }
  refreshAllControls();
  updateUndoButtons();
  drawVisualizer();
  requestAnimationFrame(frame);
  post({ type: 'getState' });
  post({ type: 'listUserPresets' });
})();
