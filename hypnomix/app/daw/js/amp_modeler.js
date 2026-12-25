/* HypnoDAW · Amp & Tone Studio UI Panel (Moises / Hardware-Craft Faceplate)
 *
 * Tactile amp & cab IR faceplate celebrating human pick dynamics:
 *  - Gain, Bass, Mid, Treble, Presence, Master & featured Human Touch / Sag knob
 *  - 6 curated built-in rigs + Cab IR selector & mix
 *  - Drag-and-drop .nam model loader + Tone3000 community helper
 *  - Reference Tone Match (spectral + crest factor preservation)
 *  - Instant A/B Bypass & WebAudio audition preview
 *
 * The panel is built once per mount and then only updated in place. A knob that is being
 * dragged or has keyboard focus must stay the same element, or the browser drops both.
 *
 * Mount / Control API:
 *   window.HX.ampModeler.open()
 *   window.HX.ampModeler.close()
 *   window.HX.ampModeler.toggle()
 *   window.HX.ampModeler.mount(containerEl)
 *   window.HX.ampModeler.unmount()
 *   window.HX.ampModeler.loadRig(rigId)
 *   window.HX.ampModeler.setParams({ gain: 0.5, bypass: false })
 *   window.HX.ampModeler.getState()
 *   window.HX.ampModeler.refreshLibrary()
 *   window.HX.ampModeler.cabResponse(cabId, mix)   the curve of a built-in cab, in dB (null: not known)
 * Every change also fires `hx:amp-modeler-change` on window with getState() as its detail.
 */
(() => {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const API_ROOT = '/api/daw/amp-modeler';
  const TONE3000_URL = 'https://www.tone3000.com';

  const FALLBACK_RIGS = [
    {
      id: 'clean-twin',
      name: 'Clean Twin',
      category: 'clean',
      tagline: 'Glassy headroom & chime',
      description: 'Classic American clean combo with lush headroom, bell-like highs, and gentle touch compression.',
      cab_id: 'cab-2x12-vintage',
      params: { gain: 0.26, bass: 0.52, mid: 0.45, treble: 0.62, presence: 0.56, master: 0.72, sag: 0.25, cab_mix: 1.0, bypass: false },
    },
    {
      id: 'edge-tweed',
      name: 'Edge-of-Breakup Tweed',
      category: 'crunch',
      tagline: 'Cleans up softly, blooms hard',
      description: 'Touch-sensitive vintage tweed circuit celebrating pick dynamics and warm, chewy power-amp sag.',
      cab_id: 'cab-1x12-open',
      params: { gain: 0.46, bass: 0.54, mid: 0.58, treble: 0.56, presence: 0.50, master: 0.70, sag: 0.62, cab_mix: 1.0, bypass: false },
    },
    {
      id: 'british-crunch',
      name: 'British Crunch',
      category: 'crunch',
      tagline: 'Punchy midrange bark',
      description: 'EL34-voiced British stack with rich upper-mid harmonics and responsive palm-mute punch.',
      cab_id: 'cab-4x12-greenback',
      params: { gain: 0.64, bass: 0.52, mid: 0.64, treble: 0.60, presence: 0.62, master: 0.68, sag: 0.48, cab_mix: 1.0, bypass: false },
    },
    {
      id: 'modern-high-gain',
      name: 'Modern High-Gain',
      category: 'high-gain',
      tagline: 'Tight lows & clear attack',
      description: 'Cascaded high-gain preamp with tight low-end control and focused presence that keeps notes clear.',
      cab_id: 'cab-4x12-modern',
      params: { gain: 0.82, bass: 0.54, mid: 0.52, treble: 0.64, presence: 0.66, master: 0.65, sag: 0.30, cab_mix: 1.0, bypass: false },
    },
    {
      id: 'warm-bass-di',
      name: 'Warm Bass DI',
      category: 'bass',
      tagline: 'Deep tube low-end pocket',
      description: 'Classic tube bass DI blended with a warm 1x15 cab for weight, growl, and solid pocket.',
      cab_id: 'cab-1x15-bass',
      params: { gain: 0.34, bass: 0.62, mid: 0.48, treble: 0.48, presence: 0.42, master: 0.74, sag: 0.38, cab_mix: 0.65, bypass: false },
    },
    {
      id: 'acoustic-mic',
      name: 'Acoustic Mic',
      category: 'acoustic',
      tagline: 'Studio mic air & wood',
      description: 'Transparent preamp warmth paired with studio condenser body modeling for acoustic instruments.',
      cab_id: 'cab-acoustic-mic',
      params: { gain: 0.18, bass: 0.48, mid: 0.46, treble: 0.56, presence: 0.60, master: 0.78, sag: 0.15, cab_mix: 0.80, bypass: false },
    },
  ];

  const FALLBACK_CABS = [
    { id: 'cab-off', name: 'Direct / Cab Off', builtin: true },
    { id: 'cab-1x12-open', name: '1x12 Open Back', builtin: true },
    { id: 'cab-2x12-vintage', name: '2x12 Vintage Open', builtin: true },
    { id: 'cab-4x12-greenback', name: '4x12 Greenback', builtin: true },
    { id: 'cab-4x12-modern', name: '4x12 Modern V30', builtin: true },
    { id: 'cab-1x15-bass', name: '1x15 Warm Bass', builtin: true },
    { id: 'cab-acoustic-mic', name: 'Acoustic Studio Mic', builtin: true },
  ];

  /* The voicing of the built-in cabs, as in BUILTIN_CABS in daw_amp_modeler.py: the library answer carries only
     names and descriptions, and the curve on the panel must be the cab's own. Peaks are [Hz, dB, Q]. */
  const CAB_VOICING = {
    'cab-1x12-open': { hp: 92, lp: 5200, peaks: [[148, 3.5, 1.6], [2350, 2.6, 1.8], [860, -1.8, 2]], roomMs: 1.6, room: 0.08 },
    'cab-2x12-vintage': { hp: 78, lp: 5900, peaks: [[122, 3, 1.6], [2850, 3.2, 1.8], [720, -2.4, 2]], roomMs: 1.8, room: 0.07 },
    'cab-4x12-greenback': { hp: 82, lp: 4500, peaks: [[115, 4.2, 1.6], [1850, 3.6, 1.8], [3400, -3, 2]], roomMs: 1.2, room: 0.05 },
    'cab-4x12-modern': { hp: 88, lp: 5100, peaks: [[108, 4, 1.6], [2650, 4.2, 1.8], [580, -2.8, 2]], roomMs: 1.1, room: 0.04 },
    'cab-1x15-bass': { hp: 38, lp: 3400, peaks: [[78, 4.5, 1.6], [1100, 1.8, 1.8], [360, -2.2, 2]], roomMs: 1.9, room: 0.05 },
    'cab-acoustic-mic': { hp: 65, lp: 12500, peaks: [[195, 2.2, 2.4], [5200, 2.4, 1.1], [420, -1.6, 1.8]], roomMs: 2.1, room: 0.09 },
  };
  const CURVE_W = 320;
  const CURVE_H = 72;
  const CURVE_POINTS = 97; // 20 Hz to 20 kHz in even steps to the ear, 32 a decade
  const CURVE_TOP_DB = 12;
  const CURVE_BOTTOM_DB = -24;
  const LED_COUNT = 12;

  const tenths = (v) => (v * 10).toFixed(1);
  const percent = (v) => Math.round(v * 100) + '%';

  const KNOBS = [
    { key: 'gain', label: 'Gain', def: 0.46, fmt: tenths },
    { key: 'bass', label: 'Bass', def: 0.54, fmt: tenths },
    { key: 'mid', label: 'Mid', def: 0.58, fmt: tenths },
    { key: 'treble', label: 'Treble', def: 0.56, fmt: tenths },
    { key: 'presence', label: 'Presence', def: 0.50, fmt: tenths },
    { key: 'master', label: 'Master', def: 0.70, fmt: tenths },
    { key: 'sag', label: 'Human Touch', def: 0.62, featured: true, fmt: percent },
  ];
  const PARAM_KEYS = KNOBS.map((k) => k.key).concat('cab_mix');

  // Checked before a file is read. Files travel inside the JSON request, where base64 makes them a third
  // larger: 18 MB becomes 24 MB, just inside the app's 25 MB request limit. Cab IRs have their own 10 MB limit.
  const MAX_UPLOAD_BYTES = 18 * 1024 * 1024;
  const MAX_IR_BYTES = 10 * 1024 * 1024;
  const PREVIEW_CLIP_SEC = 15; // as MAX_PREVIEW_SEC and MAX_PRINT_SEC in daw_amp_modeler.py
  const PRINT_MAX_SEC = 600;
  const megabytes = (bytes) => bytes / (1024 * 1024) + ' MB';
  const LIMITS = {
    nam: 'Max ' + megabytes(MAX_UPLOAD_BYTES) + ' (.nam capture)',
    ref: 'Max ' + megabytes(MAX_UPLOAD_BYTES) + ' (.wav reference)',
    ir: 'Max ' + megabytes(MAX_IR_BYTES) + ' (.wav cabinet IR)',
    all: 'Max ' + megabytes(MAX_UPLOAD_BYTES) + ' (.nam / ref WAV) · ' + megabytes(MAX_IR_BYTES) + ' cab IR',
  };

  const state = {
    open: false,
    inline: false,
    rigId: 'edge-tweed',
    cabId: 'cab-1x12-open',
    userIr: null,
    namModel: null,
    renderedMode: null, // how the engine really played the loaded capture, once it has
    bypass: false,
    params: Object.assign({}, FALLBACK_RIGS[1].params),
    presets: FALLBACK_RIGS.slice(),
    cabs: FALLBACK_CABS.slice(),
    namModels: [],
    userIrs: [],
    directories: { amps_dir: '~/.hypnomix/amps', tone3000_dir: '~/.hypnomix/amps/tone3000' },
    toneMatch: null,
    postEq: null,
    busy: false,
    playing: false,
    useRiff: false, // the person chose the test riff although a clip is selected
    statusText: 'Ready · Play softly to clean up organically, dig in for tube bloom.',
  };

  let rootEl = null;
  let opener = null; // what had the focus before the drawer opened
  let ui = null; // the mounted panel's elements, kept until it is unmounted
  let audioCtx = null;
  let previewSrc = null;
  const cabSpectra = {}; // cab id -> its spectrum, worked out once
  let previewTicket = 0; // closing the panel cancels a preview that is still rendering

  function clamp01(v) {
    const n = Number(v);
    if (!Number.isFinite(n)) return 0;
    return Math.max(0, Math.min(1, n));
  }

  function toast(msg, ms) {
    if (typeof HX.toast === 'function') HX.toast(msg, ms || 2400);
  }

  function h(tag, attrs, ...children) {
    const parts = tag.split(/(?=[.#])/);
    const el = document.createElement(parts[0] || 'div');
    for (let i = 1; i < parts.length; i++) {
      if (parts[i][0] === '#') el.id = parts[i].slice(1);
      else if (parts[i][0] === '.') el.classList.add(parts[i].slice(1));
    }
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        const v = attrs[k];
        if (v == null || v === false) return;
        if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : String(v));
      });
    }
    children.flat(Infinity).forEach((c) => {
      if (c == null || c === false) return;
      el.append(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    });
    return el;
  }

  /* ---- In-place updates: write only what changed ---- */
  function setText(el, text) {
    if (el.textContent !== text) el.textContent = text;
  }

  function setAttr(el, name, value) {
    if (el.getAttribute(name) !== value) el.setAttribute(name, value);
  }

  /** Rebuild a list only when what it shows has changed. */
  function setList(el, items, build) {
    const key = JSON.stringify(items);
    if (el.hxListKey === key) return;
    el.hxListKey = key;
    el.replaceChildren(...items.map(build));
  }

  /** Paths are shown from the home folder, never with the account name in them. */
  function shortPath(path) {
    return String(path || '')
      .replace(/^(?:\/Users|\/home)\/[^/]+(?=\/|$)/, '~')
      .replace(/^[A-Za-z]:[\\/]Users[\\/][^\\/]+(?=[\\/]|$)/i, '~');
  }

  async function api(method, subPath, body) {
    const headers = { 'Content-Type': 'application/json' };
    if (window.HX_TOKEN && window.HX_TOKEN !== '__TOKEN__') {
      headers['X-Hypnomix-Token'] = window.HX_TOKEN;
    }
    const opts = { method, headers };
    if (body !== undefined && method !== 'GET') {
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(API_ROOT + subPath, opts);
    const data = await res.json().catch(() => ({ ok: false, error: 'Invalid server response' }));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || ('Request failed (' + res.status + ')'));
    }
    return data;
  }

  function currentRig() {
    return state.presets.find((r) => r.id === state.rigId) || state.presets[0] || FALLBACK_RIGS[1];
  }

  function toneName() {
    return state.namModel ? state.namModel.name : currentRig().name;
  }

  /* ---- The clip selected in the song ---- */
  /** { track, clip } of an audio clip of the song, or null. */
  function audioClip(id) {
    const hit = id && typeof HX.findClip === 'function' ? HX.findClip(id) : null;
    return hit && hit.track && hit.clip && hit.clip.kind === 'audio' ? hit : null;
  }

  function selectedClip() {
    return clipsUnusable() ? null : audioClip(HX.S && HX.S.ui && HX.S.ui.clipId);
  }

  /** Why no clip of this page can be read at all, or ''. */
  function clipsUnusable() {
    if (!HX.api || !HX.api.inApp || !HX.stemSeparate || !HX.stemSeparate.clipSource) return 'Open a song in the HypnoMix app first';
    if (HX.userMock) return 'The demo song has no audio files. Open your own song first';
    return '';
  }

  function whyNoClip() {
    return clipsUnusable() || (selectedClip() ? '' : 'Select an audio clip in your song first');
  }

  function whyNoPrint() {
    const why = whyNoClip();
    if (why) return why;
    if (!HX.mcp || !HX.mcp.connected) return 'Open a song first: printing adds a track to it';
    return state.bypass ? 'A/B Bypass is on, so there is no amp tone to print. Turn it off first' : '';
  }

  const auditionsClip = () => !state.useRiff && !whyNoClip();
  const clipTitle = (hit) => hit.clip.name || hit.track.name || 'clip';

  /** The request fields that name the clip's audio. The app reads it only from inside the open song's folder. */
  async function clipFields(hit, forPrint) {
    const src = await HX.stemSeparate.clipSource(hit.clip);
    if (!src.path) throw new Error('the audio file behind “' + clipTitle(hit) + '” could not be found');
    if (forPrint && src.warped) throw new Error('this clip is warped, so its file runs at another speed than the song. Turn Warp off for it first');
    if (forPrint && (src.offsetS == null || !src.lengthS)) throw new Error('the engine did not say which part of its file this clip plays. Try again');
    if (forPrint && src.lengthS > PRINT_MAX_SEC) throw new Error('this clip is longer than 10 minutes. Split it and print each part');
    const out = { audio_path: src.path, offset_sec: src.offsetS || 0, gain_db: src.gainDb || 0 };
    if (src.paths.length > 1) out.audio_paths = src.paths;
    const length = src.lengthS || PREVIEW_CLIP_SEC;
    out.length_sec = forPrint ? length : Math.min(length, PREVIEW_CLIP_SEC);
    return out;
  }

  /** The request fields that describe the sound on the panel. */
  function toneFields() {
    const out = {
      rig_id: state.rigId,
      params: Object.assign({}, state.params, { bypass: state.bypass }),
      post_eq: state.postEq,
      bypass: state.bypass,
    };
    if (state.userIr) out.ir_id = state.userIr.id;
    else out.cab_id = state.cabId;
    if (state.namModel) out.nam_id = state.namModel.id;
    return out;
  }

  /** What the loaded capture really is: its own network, or an amp model shaped by it. */
  function captureMode() {
    const m = state.namModel;
    if (!m) return null;
    const mode = state.renderedMode || { mode: m.inference_mode, reason: m.mode_reason };
    return mode.mode === 'neural'
      ? { neural: true, label: 'Neural Capture', reason: 'Playing the capture’s own trained network.' }
      : {
          neural: false,
          label: 'Hybrid Tone Model',
          reason: (mode.reason || 'This capture can’t be played exactly') +
            ', so HypnoDAW shapes its own amp model to match. Not an exact copy.',
        };
  }

  function selectCapture(model) {
    state.namModel = model || null;
    state.renderedMode = null;
  }

  /* ---- Cabinet curve: the same impulse response the engine plays, worked out here ---- */
  const curveFreq = (i) => 20 * Math.pow(10, (3 * i) / (CURVE_POINTS - 1));

  function biquad(kind, hz, q, db) {
    const w = (2 * Math.PI * hz) / 48000;
    const cos = Math.cos(w);
    const al = Math.sin(w) / (2 * q);
    if (kind === 'peak') {
      const amp = Math.pow(10, db / 40);
      return [1 + al * amp, -2 * cos, 1 - al * amp, 1 + al / amp, -2 * cos, 1 - al / amp];
    }
    const s = kind === 'hp' ? 1 : -1;
    const b0 = (1 + s * cos) / 2;
    return [b0, -s * (1 + s * cos), b0, 1 + al, -2 * cos, 1 - al];
  }

  function cabTaps(v, channel) {
    const n = 128;
    const x = new Array(n).fill(0);
    x[0] = 1;
    const at = (ms, lo, hi) => Math.floor(Math.max(lo, Math.min(hi, ms * 0.001 * 48000)));
    if (channel === 0) x[at(v.roomMs, 8, n - 16)] += v.room;
    else x[at(v.roomMs + 0.35, 10, n - 12)] -= v.room * 0.85;
    const stages = [biquad('hp', v.hp, 0.72), biquad('lp', v.lp, 0.78)]
      .concat(v.peaks.map((p) => biquad('peak', p[0], p[2], p[1])));
    stages.forEach(([b0, b1, b2, a0, a1, a2]) => {
      let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
      for (let i = 0; i < n; i++) {
        const y = (b0 * x[i] + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2) / a0;
        x2 = x1; x1 = x[i]; y2 = y1; y1 = y;
        x[i] = y;
      }
    });
    for (let i = 0; i < 16; i++) x[n - 16 + i] *= 0.5 * (1 + Math.cos((Math.PI * i) / 16));
    return x;
  }

  function cabSpectrum(cabId) {
    if (cabSpectra[cabId]) return cabSpectra[cabId];
    const channels = [0, 1].map((c) => cabTaps(CAB_VOICING[cabId], c));
    // The engine plays every cab at the same energy, with a ceiling on its highest peak
    const energy = channels.reduce((sum, taps) => sum + taps.reduce((e, t) => e + t * t, 0), 0) / 2;
    const peak = Math.max(...channels.map((taps) => Math.max(...taps.map(Math.abs))));
    let norm = 1 / Math.sqrt(energy);
    if (peak * norm > 3.5) norm = 3.5 / peak;
    norm = Math.max(0.05, Math.min(12, norm));
    const spectrum = channels.map((taps) => {
      const bins = [];
      for (let k = 0; k < CURVE_POINTS; k++) {
        const w = (2 * Math.PI * curveFreq(k)) / 48000;
        let re = 0, im = 0;
        taps.forEach((t, i) => { re += t * Math.cos(w * i); im -= t * Math.sin(w * i); });
        bins.push([re * norm, im * norm]);
      }
      return bins;
    });
    cabSpectra[cabId] = spectrum;
    return spectrum;
  }

  /** dB at each curve point with Cab Mix counted in; null when this panel cannot know the cab's response. */
  function cabResponse(cabId, mix) {
    if (cabId === 'cab-off') return new Array(CURVE_POINTS).fill(0);
    if (!Object.prototype.hasOwnProperty.call(CAB_VOICING, cabId)) return null;
    const m = clamp01(mix);
    const [left, right] = cabSpectrum(cabId);
    const power = ([re, im]) => Math.pow(1 - m + m * re, 2) + Math.pow(m * im, 2);
    return left.map((bin, k) => 10 * Math.log10(Math.max(1e-9, (power(bin) + power(right[k])) / 2)));
  }

  function updateCabCurve() {
    const db = state.userIr ? null : cabResponse(state.cabId, state.params.cab_mix);
    const cab = state.cabs.find((c) => c.id === state.cabId);
    const name = state.userIr ? state.userIr.name : (cab ? cab.name : state.cabId);
    ui.curve.classList.toggle('is-unknown', !db);
    if (db) {
      const line = 'M' + db.map((v, k) => {
        const y = ((CURVE_TOP_DB - Math.max(CURVE_BOTTOM_DB, Math.min(CURVE_TOP_DB, v))) / (CURVE_TOP_DB - CURVE_BOTTOM_DB)) * CURVE_H;
        return ((k / (CURVE_POINTS - 1)) * CURVE_W).toFixed(1) + ' ' + y.toFixed(1);
      }).join('L');
      setAttr(ui.curveLine, 'd', line);
      setAttr(ui.curveArea, 'd', line + 'V' + CURVE_H + 'H0Z');
    }
    const note = !db
      ? 'Response not measured for this IR'
      : (state.cabId === 'cab-off' ? 'Cab off: flat response' : 'Calculated cab response, Cab Mix included');
    setText(ui.curveNote, note);
    setAttr(ui.curve, 'aria-label', 'Cabinet response, ' + name + '. ' + note);
  }

  function buildCabCurve() {
    const part = (tag, attrs) => {
      const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
      Object.keys(attrs).forEach((k) => el.setAttribute(k, String(attrs[k])));
      return el;
    };
    const svg = part('svg', {
      class: 'hx-amp-curve-svg', width: CURVE_W, height: CURVE_H, viewBox: `0 0 ${CURVE_W} ${CURVE_H}`,
      preserveAspectRatio: 'none', 'aria-hidden': 'true', focusable: 'false',
    });
    const x = (hz) => ((Math.log10(hz / 20) / 3) * CURVE_W).toFixed(1);
    svg.appendChild(part('path', {
      class: 'hx-amp-curve-grid',
      d: [100, 1000, 10000].map((hz) => `M${x(hz)} 0V${CURVE_H}`).join('') + `M0 ${CURVE_H / 3}H${CURVE_W}`,
    }));
    ui.curveArea = part('path', { class: 'hx-amp-curve-area', d: '' });
    ui.curveLine = part('path', { class: 'hx-amp-curve-line', d: '' });
    svg.appendChild(ui.curveArea);
    svg.appendChild(ui.curveLine);
    ui.curve = h('div.hx-amp-curve', { role: 'img' }, svg,
      h('div.hx-amp-curve-axis', { 'aria-hidden': 'true' },
        h('span.is-100', null, '100 Hz'), h('span.is-1k', null, '1 kHz'), h('span.is-10k', null, '10 kHz')));
    ui.curveNote = h('div.hx-amp-curve-note');
    return h('div.hx-amp-curve-box', null, ui.curve, ui.curveNote);
  }

  /* ---- SVG Rotary Knob (explicit width/height for WebKit safety) ---- */
  const DIAL_CENTER = 29;
  const DIAL_RADIUS = 23;
  const DIAL_START_DEG = 135;
  const DIAL_SWEEP_DEG = 270;

  function arcPath(a0, a1) {
    const at = (deg) => {
      const rad = (deg * Math.PI) / 180;
      return (DIAL_CENTER + DIAL_RADIUS * Math.cos(rad)).toFixed(2) + ' ' +
        (DIAL_CENTER + DIAL_RADIUS * Math.sin(rad)).toFixed(2);
    };
    return `M ${at(a0)} A ${DIAL_RADIUS} ${DIAL_RADIUS} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${at(a1)}`;
  }

  function buildKnobSvg() {
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('class', 'hx-amp-knob-svg');
    svg.setAttribute('width', '58');
    svg.setAttribute('height', '58');
    svg.setAttribute('viewBox', '0 0 58 58');
    svg.setAttribute('aria-hidden', 'true');

    const part = (tag, cls, attrs) => {
      const el = document.createElementNS(svgNS, tag);
      el.setAttribute('class', cls);
      Object.keys(attrs).forEach((k) => el.setAttribute(k, String(attrs[k])));
      svg.appendChild(el);
      return el;
    };
    part('path', 'hx-amp-knob-track', { d: arcPath(DIAL_START_DEG, DIAL_START_DEG + DIAL_SWEEP_DEG) });
    const arc = part('path', 'hx-amp-knob-arc', { d: '' });
    part('circle', 'hx-amp-knob-cap', { cx: DIAL_CENTER, cy: DIAL_CENTER, r: 16.5 });
    // Drawn pointing right; turning the knob only changes its rotation
    const pointer = part('line', 'hx-amp-knob-ptr', {
      x1: DIAL_CENTER + 5, y1: DIAL_CENTER, x2: DIAL_CENTER + 14.2, y2: DIAL_CENTER,
    });
    return { svg, arc, pointer };
  }

  function buildKnob(spec) {
    const { svg, arc, pointer } = buildKnobSvg();
    const dial = h('div.hx-amp-knob-dial', {
      role: 'slider',
      tabindex: '0',
      'aria-label': spec.label + (spec.featured ? ' / Power-Amp Sag' : ''),
      'aria-orientation': 'vertical',
      'aria-valuemin': '0',
      'aria-valuemax': '100',
      title: spec.label + ' — drag vertically, scroll, use arrows, or double-click to reset',
    }, svg);
    const valueEl = h('div.hx-amp-knob-val');

    const update = () => {
      const val = clamp01(state.params[spec.key]);
      const deg = DIAL_START_DEG + DIAL_SWEEP_DEG * val;
      setAttr(pointer, 'transform', `rotate(${deg.toFixed(2)} ${DIAL_CENTER} ${DIAL_CENTER})`);
      setAttr(arc, 'd', val > 0.005 ? arcPath(DIAL_START_DEG, deg) : '');
      setAttr(dial, 'aria-valuenow', String(Math.round(val * 100)));
      setAttr(dial, 'aria-valuetext', spec.fmt(val));
      setText(valueEl, spec.fmt(val));
    };

    // Small moves add up here, so a slow drag or a gentle scroll is not lost to rounding
    let exact = 0;
    const nudge = (delta) => {
      const shown = clamp01(state.params[spec.key]);
      if (Math.abs(exact - shown) > 0.0006) exact = shown;
      exact = clamp01(exact + delta);
      setParam(spec.key, exact);
    };

    let drag = null; // { id, y } of the pointer turning this knob
    dial.addEventListener('pointerdown', (e) => {
      if (drag || e.button > 0) return;
      e.preventDefault(); // no text selection; it also stops the browser focusing the dial, so do that here
      dial.focus({ preventScroll: true });
      dial.setPointerCapture(e.pointerId);
      drag = { id: e.pointerId, y: e.clientY };
    });
    dial.addEventListener('pointermove', (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dy = drag.y - e.clientY;
      drag.y = e.clientY;
      if (dy) nudge(dy / (e.shiftKey ? 450 : 170));
    });
    const endDrag = (e) => {
      if (drag && e.pointerId === drag.id) drag = null;
    };
    ['pointerup', 'pointercancel', 'lostpointercapture'].forEach((type) => dial.addEventListener(type, endDrag));

    dial.addEventListener('wheel', (e) => {
      e.preventDefault();
      const scroll = (e.deltaY || e.deltaX) * (e.deltaMode === 1 ? 33 : 1); // Shift turns the wheel sideways on a Mac
      const full = e.shiftKey ? 0.01 : 0.04; // one notch of a mouse wheel; a trackpad sends many small moves
      nudge(-Math.max(-1, Math.min(1, scroll / 100)) * full);
    }, { passive: false });

    dial.addEventListener('dblclick', () => {
      const def = currentRig().params[spec.key];
      setParam(spec.key, def != null ? def : spec.def);
    });

    const KEY_STEPS = {
      ArrowUp: 0.04, ArrowRight: 0.04, ArrowDown: -0.04, ArrowLeft: -0.04,
      PageUp: 0.12, PageDown: -0.12, Home: -1, End: 1,
    };
    dial.addEventListener('keydown', (e) => {
      if (!(e.key in KEY_STEPS) || e.metaKey || e.ctrlKey || e.altKey) return;
      e.preventDefault();
      e.stopPropagation();
      nudge(KEY_STEPS[e.key]);
    });

    const cell = h('div.hx-amp-knob-cell' + (spec.featured ? '.is-featured' : ''), null,
      dial,
      h('div.hx-amp-knob-label', null, spec.label),
      valueEl
    );
    return { cell, dial, update };
  }

  /* ---- Parameter changes: touch only the control that moved ---- */
  function updateParam(key) {
    if (!ui) return;
    if (key === 'cab_mix') {
      const pct = String(Math.round(clamp01(state.params.cab_mix) * 100));
      if (ui.cabMix.value !== pct) ui.cabMix.value = pct;
      setAttr(ui.cabMix, 'aria-valuetext', pct + '%');
      setText(ui.cabMixValue, pct + '%');
      updateCabCurve();
      return;
    }
    if (ui.knobs[key]) ui.knobs[key].update();
    if (key === 'sag') {
      const pct = Math.round(clamp01(state.params.sag) * 100);
      setText(ui.feel, pct >= 50
        ? 'Touch Sensitive (' + pct + '%) · Soft pick cleans up'
        : 'Tight Headroom (' + pct + '% sag)');
      const lit = Math.round(clamp01(state.params.sag) * LED_COUNT);
      ui.leds.forEach((led, i) => led.classList.toggle('is-lit', i < lit));
    }
  }

  function storeParam(key, val) {
    const n = typeof val === 'number' ? val : NaN;
    if (!Number.isFinite(n) || !PARAM_KEYS.includes(key)) return false;
    const next = Math.round(clamp01(n) * 1000) / 1000;
    if (next === state.params[key]) return false;
    state.params[key] = next;
    return true;
  }

  function setParam(key, val) {
    if (!storeParam(key, val)) return;
    updateParam(key);
    emitChange();
  }

  function emitChange() {
    try {
      window.dispatchEvent(new CustomEvent('hx:amp-modeler-change', { detail: getState() }));
    } catch (_) {}
  }

  /* ---- WebAudio Offline Preview Playback ---- */
  function stopPreview() {
    previewTicket++;
    if (previewSrc) {
      previewSrc.onended = null;
      try { previewSrc.stop(); } catch (_) {}
      try { previewSrc.disconnect(); } catch (_) {}
      previewSrc = null;
    }
    state.playing = false;
  }

  function decodeBase64Bytes(b64) {
    const bin = atob(b64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    return arr.buffer;
  }

  /** Run one job at a time with the panel marked busy. `failed` starts the message if it goes wrong. */
  async function whileBusy(message, failed, job) {
    if (state.busy) {
      toast('One moment — still working on the last step.', 2000);
      return;
    }
    state.busy = true;
    state.statusText = message;
    render();
    try {
      await job();
    } catch (err) {
      state.statusText = failed + ': ' + (err && err.message ? err.message : String(err));
      toast(state.statusText, 3200);
    } finally {
      state.busy = false;
      render();
    }
  }

  async function auditionPreview() {
    if (state.playing) {
      stopPreview();
      render();
      return;
    }
    const hit = auditionsClip() ? selectedClip() : null;
    const what = hit ? '“' + clipTitle(hit) + '”' : 'the test riff';
    const message = state.bypass ? 'Rendering ' + what + ' dry (A/B Bypass)…' : 'Rendering ' + what + ' through the amp & cab…';
    await whileBusy(message, 'Preview error', async () => {
      const ticket = ++previewTicket;
      const model = state.namModel;
      const name = state.bypass ? 'Dry Bypass' : toneName();
      const body = toneFields();
      if (hit) Object.assign(body, await clipFields(hit, false));
      else body.duration_sec = 2.4;
      const data = await api('POST', '/preview', body);

      if (model && model === state.namModel && data.nam_mode) {
        state.renderedMode = { mode: data.nam_mode, reason: data.nam_mode_reason };
      }
      state.statusText = (hit ? clipTitle(hit) : 'Test riff') + ' · ' + name + ' · Dynamics ' + data.crest_db + ' dB' +
        (state.bypass ? '' : ' · Sag ' + data.sag_db + ' dB');

      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx || !data.wav_base64 || ticket !== previewTicket) return;
      const shared = window.__hxSharedAudioCtx;
      if (!audioCtx || audioCtx.state === 'closed') {
        audioCtx = shared && shared.state !== 'closed' ? shared : new Ctx();
        window.__hxSharedAudioCtx = audioCtx;
      }
      if (audioCtx.state === 'suspended') {
        try { await audioCtx.resume(); } catch (_) {}
      }
      const audioBuf = await audioCtx.decodeAudioData(decodeBase64Bytes(data.wav_base64));
      if (ticket !== previewTicket) return;
      previewSrc = audioCtx.createBufferSource();
      previewSrc.buffer = audioBuf;
      previewSrc.connect(audioCtx.destination);
      previewSrc.onended = () => {
        stopPreview();
        render();
      };
      state.playing = true;
      previewSrc.start(0);
    });
  }

  /* ---- Print: the whole clip through this tone, on a new track ---- */
  const songKey = () => {
    const sess = (HX.S && HX.S.session) || {};
    return [sess.path || sess.dir || HX.engineSessionPath || '', sess.name || ''].join('|');
  };

  async function printToTrack() {
    const why = whyNoPrint();
    if (why) {
      toast(why + '.', 3600);
      return;
    }
    const clipId = selectedClip().clip.id;
    const tone = toneName();
    const song = songKey();
    await whileBusy('Printing “' + clipTitle(selectedClip()) + '” through ' + tone + '…', 'Could not print', async () => {
      const start = selectedClip();
      const body = Object.assign(toneFields(), await clipFields(start, true), { track_name: start.track.name || 'Track', tone_name: tone });
      const res = await api('POST', '/apply', body);
      const saved = 'The print is saved as “' + res.filename + '” in the song’s ' + res.folder + ' folder';
      if (songKey() !== song) throw new Error('another song is open now. ' + saved);
      const now = audioClip(clipId); // the clip may have moved, or gone, while this was rendering
      if (!now) throw new Error('the clip is no longer in the song. ' + saved);
      const name = (now.track.name || 'Track') + ' · ' + tone;
      const made = await HX.stemSeparate.addCompanionTrack(now.track, now.clip, {
        path: res.import_path, name, label: tone, color: now.track.color,
      }, 'Print Amp Tone: ' + name);
      if (!made) throw new Error('the engine did not add the track, so the song is as it was. ' + saved);
      // Back to the dry clip: the next Audition or Print starts from it, never from an already amped sound
      if (typeof HX.select === 'function') HX.select(now.track.id, clipId);
      const others = (now.track.clips || []).length > 1 ? ' (with every clip on it)' : '';
      const turned = res.trim_db < -0.05 ? ' Turned down ' + Math.abs(res.trim_db).toFixed(1) + ' dB so it does not clip.' : '';
      state.statusText = 'Printed “' + name + '” on a new track. The dry track is kept and muted' + others + '; Undo brings it back.' + turned;
      toast(state.statusText, 6000);
    });
  }

  function chooseSource(riff) {
    const why = riff ? '' : whyNoClip();
    if (why) {
      toast(why + '.', 3200);
      return;
    }
    if (state.playing) stopPreview();
    state.useRiff = riff;
    render();
  }

  let lastClipId = null;
  function selectionChanged() {
    const id = (HX.S && HX.S.ui && HX.S.ui.clipId) || null;
    if (id !== lastClipId && id) state.useRiff = false; // a newly chosen clip is what the person wants to hear
    lastClipId = id;
    if (state.open) render();
  }
  if (typeof HX.on === 'function') ['select', 'session', 'mode'].forEach((ev) => HX.on(ev, selectionChanged));

  /* ---- Library & File Helpers ---- */
  async function refreshLibrary(forceScan) {
    let data;
    try {
      data = await api(forceScan ? 'POST' : 'GET', forceScan ? '/scan' : '/library');
    } catch (err) {
      /* Built-in presets stay usable without the library */
      if (forceScan) {
        state.statusText = 'Could not scan the folder: ' + err.message;
        toast(state.statusText, 3200);
        render();
      }
      return;
    }
    if (Array.isArray(data.presets) && data.presets.length) state.presets = data.presets;
    if (Array.isArray(data.cabs) && data.cabs.length) state.cabs = data.cabs;
    if (Array.isArray(data.nam_models)) state.namModels = data.nam_models;
    if (Array.isArray(data.user_irs)) state.userIrs = data.user_irs;
    if (data.directories) state.directories = data.directories;
    if (forceScan) {
      const skipped = Array.isArray(data.errors) ? data.errors.length : 0;
      state.statusText = 'Found ' + state.namModels.length + ' .nam captures & ' + state.userIrs.length + ' cab IRs' +
        (skipped ? ' · ' + skipped + ' could not be read (' + data.errors[0].file + ')' : '') + '.';
      toast(state.statusText, 2200);
    }
    // A capture or cab whose file has gone can no longer be played
    const gone = [];
    if (state.namModel && !state.namModels.some((m) => m.id === state.namModel.id)) {
      gone.push(state.namModel.name);
      selectCapture(null);
    }
    if (state.userIr && !state.userIrs.some((u) => u.id === state.userIr.id)) {
      gone.push(state.userIr.name);
      state.userIr = null;
    }
    if (gone.length) {
      state.statusText = 'No longer in your library: ' + gone.join(', ') + '. The built-in sound is back.';
      emitChange();
    }
    render();
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const res = String(reader.result || '');
        const comma = res.indexOf(',');
        resolve(comma >= 0 ? res.slice(comma + 1) : res);
      };
      reader.onerror = () => reject(new Error('Could not read file'));
      reader.readAsDataURL(file);
    });
  }

  function fileFits(file, ext, maxBytes, wrongType, tooLarge) {
    if (!file) return false;
    let problem = '';
    if (!file.name.toLowerCase().endsWith(ext)) problem = wrongType;
    else if (file.size > maxBytes) problem = tooLarge;
    if (problem) toast(problem, 4200);
    return !problem;
  }

  async function handleNamFile(file) {
    if (!fileFits(file, '.nam', MAX_UPLOAD_BYTES, 'Please drop a Neural Amp Modeler (.nam) file.',
      'This .nam capture is larger than 18 MB — copy it into your drop folder, then press Rescan Folder')) return;
    await whileBusy('Importing ' + file.name + '…', 'Could not load .nam', async () => {
      const text = await file.text();
      const res = await api('POST', '/import-nam', { filename: file.name, content: text });
      selectCapture(res.model);
      state.statusText = 'Loaded ' + res.model.name + ' · ' + captureMode().label;
      toast('Loaded .nam capture: ' + res.model.name, 2600);
      emitChange();
      await refreshLibrary(false);
    });
  }

  async function handleIrFile(file) {
    if (!fileFits(file, '.wav', MAX_IR_BYTES, 'Cabinet IRs must be .wav files.',
      'This cabinet IR is larger than 10 MB — choose a shorter .wav (most cab IRs last under a second)')) return;
    await whileBusy('Importing cabinet IR ' + file.name + '…', 'Could not load Cab IR', async () => {
      const b64 = await fileToBase64(file);
      const res = await api('POST', '/import-ir', { filename: file.name, wav_base64: b64 });
      state.userIr = res.ir;
      state.statusText = 'Loaded Cab IR: ' + res.ir.name + ' (' + res.ir.duration_ms + ' ms)';
      toast('Loaded Cab IR: ' + res.ir.name, 2400);
      emitChange();
      await refreshLibrary(false);
    });
  }

  async function handleToneMatchFile(file) {
    if (!fileFits(file, '.wav', MAX_UPLOAD_BYTES, 'Reference audio must be a .wav file.',
      'Clip is larger than 18 MB — trim a short 10–30 second reference section for fast Tone Match')) return;
    await whileBusy('Analyzing reference tone & pick dynamics…', 'Tone Match error', async () => {
      const b64 = await fileToBase64(file);
      const res = await api('POST', '/tone-match', { wav_base64: b64 });
      state.toneMatch = res;
      state.statusText = 'Matched "' + res.recommended_rig.name + '" (' + percent(res.recommended_rig.confidence) + ' match)';
      toast('Tone Match ready: ' + res.recommended_rig.name, 2600);
    });
  }

  function applyToneMatch() {
    const tm = state.toneMatch;
    if (!tm || !tm.recommended_rig) return;
    const match = tm.recommended_rig;
    if (match.kind === 'builtin') {
      state.rigId = match.id;
      selectCapture(null);
    } else if (match.kind === 'nam') {
      const found = state.namModels.find((m) => m.id === match.id);
      if (!found) {
        state.statusText = match.name + ' is no longer in your library. Run the match again.';
        render();
        return;
      }
      selectCapture(found);
    }
    if (match.cab_id) {
      state.cabId = match.cab_id;
      state.userIr = null;
    }
    if (tm.suggested_params) {
      PARAM_KEYS.forEach((k) => storeParam(k, tm.suggested_params[k]));
      state.bypass = false;
    }
    state.postEq = Array.isArray(tm.post_eq) ? tm.post_eq : null;
    state.statusText = 'Applied Tone Match (' + match.name + ' + gentle post-EQ, dynamics intact).';
    emitChange();
    toast('Applied Tone Match: ' + match.name, 2600);
    render();
  }

  function loadRig(rigId) {
    const rig = state.presets.find((r) => r.id === rigId);
    if (!rig) return;
    state.rigId = rig.id;
    state.cabId = rig.cab_id || state.cabId;
    state.userIr = null;
    state.postEq = null;
    PARAM_KEYS.forEach((k) => storeParam(k, rig.params[k]));
    state.statusText = 'Loaded ' + rig.name + ' · ' + rig.tagline;
    emitChange();
    render();
  }

  function setBypass(on) {
    state.bypass = !!on;
    state.statusText = state.bypass
      ? 'A/B Bypassed (Dry Signal)'
      : 'Active · ' + (state.namModel ? state.namModel.name : currentRig().name);
  }

  /* ---- Panel: built once per mount ---- */
  function filePicker(label, accept, onFile) {
    return h('input.hx-amp-sr-only', {
      type: 'file',
      accept,
      'aria-label': label,
      tabindex: '-1',
      onchange: (e) => {
        const file = e.target.files && e.target.files[0];
        if (file) onFile(file);
        e.target.value = '';
      },
    });
  }

  function button(cls, label, onclick, attrs) {
    return h('button.hx-amp-btn' + cls, Object.assign({ type: 'button', onclick }, attrs), label);
  }

  function buildHead() {
    // Busy uses aria-disabled: a disabled button would lose keyboard focus halfway through
    ui.audition = button('', 'Audition Tone', auditionPreview);
    ui.print = button('', 'Print to New Track', () => { if (!state.busy) printToTrack(); });
    ui.bypass = button('', 'A/B Bypass', () => {
      setBypass(!state.bypass);
      emitChange();
      render();
    }, { 'aria-label': 'Toggle A/B Bypass' });
    ui.source = h('span.hx-amp-pill');
    ui.badge = h('span.hx-amp-pill.hx-amp-badge');
    return h('div.hx-amp-head', null,
      h('div.hx-amp-brand', null,
        h('span.hx-amp-jewel', { 'aria-hidden': 'true' }),
        (ui.title = h('span.hx-amp-title', { tabindex: '-1' }, 'Amp & Tone Studio')),
        ui.source,
        ui.badge
      ),
      h('div.hx-amp-spacer'),
      h('div.hx-amp-head-actions', null,
        ui.audition,
        ui.print,
        ui.bypass,
        state.inline ? null : button('.hx-amp-btn-icon', '×', close, { 'aria-label': 'Close Amp & Tone Studio' })
      )
    );
  }

  function buildSource() {
    ui.fromClip = button('.hx-amp-seg', 'Selected Clip', () => chooseSource(false));
    ui.fromRiff = button('.hx-amp-seg', 'Built-in Test Riff', () => chooseSource(true), { title: 'A short built-in guitar or bass phrase' });
    ui.fromNote = h('span.hx-amp-source-note');
    return h('div.hx-amp-source', null,
      h('span.hx-amp-source-label', { id: 'hx-amp-source-label' }, 'Audition'),
      h('div.hx-amp-segs', { role: 'group', 'aria-labelledby': 'hx-amp-source-label' }, ui.fromClip, ui.fromRiff),
      ui.fromNote
    );
  }

  function buildFaceplate() {
    ui.description = h('div.hx-amp-rig-desc');
    ui.feel = h('span.hx-amp-feel-text');
    ui.leds = [];
    for (let i = 0; i < LED_COUNT; i++) ui.leds.push(h('span.hx-amp-led'));
    ui.knobs = {};
    KNOBS.forEach((spec) => { ui.knobs[spec.key] = buildKnob(spec); });
    return h('div.hx-amp-faceplate', null,
      h('div.hx-amp-faceplate-top', null,
        ui.description,
        h('div.hx-amp-feel-meter', { title: 'Human Touch / Power-Amp Sag: the lights show how far the knob is turned up' },
          h('span.hx-amp-leds', { 'aria-hidden': 'true' }, ui.leds),
          ui.feel
        )
      ),
      h('div.hx-amp-knobs', { role: 'group', 'aria-label': 'Amp Tone Controls' },
        KNOBS.map((spec) => ui.knobs[spec.key].cell)
      )
    );
  }

  function buildCabCard(irInput) {
    ui.cabSelect = h('select.hx-amp-select', {
      'aria-label': 'Cabinet Impulse Response Selector',
      onchange: (e) => {
        const val = String(e.target.value || '');
        if (val.startsWith('user:')) {
          state.userIr = state.userIrs.find((u) => u.id === val.slice(5)) || null;
        } else {
          state.cabId = val.slice(8);
          state.userIr = null;
        }
        emitChange();
        render();
      },
    });
    ui.cabMix = h('input#hx-amp-cab-mix.hx-amp-range', {
      type: 'range',
      min: '0',
      max: '100',
      'aria-label': 'Cabinet IR Wet/Dry Mix',
      oninput: (e) => setParam('cab_mix', Number(e.target.value) / 100),
    });
    ui.cabMixValue = h('span.hx-amp-mono.hx-amp-mix-val');
    return h('div.hx-amp-card', null,
      h('div.hx-amp-card-head', null,
        h('span.hx-amp-card-title', null, 'Cabinet & Mic IR'),
        button('', 'Load .wav IR', () => irInput.click(), { title: LIMITS.ir })
      ),
      h('div.hx-amp-row', null, ui.cabSelect),
      h('div.hx-amp-slider-wrap', null,
        h('label', { for: 'hx-amp-cab-mix' }, 'Cab Mix'),
        ui.cabMix,
        ui.cabMixValue
      ),
      buildCabCurve()
    );
  }

  function buildNamCard(namInput) {
    ui.dropTitle = h('strong');
    ui.dropSub = h('span.hx-amp-dropzone-sub');
    const dropzone = h('div.hx-amp-dropzone', {
      role: 'button',
      tabindex: '0',
      'aria-label': 'Drop a Neural Amp Modeler .nam file or click to browse',
      title: LIMITS.nam,
      onclick: () => namInput.click(),
      onkeydown: (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          namInput.click();
        }
      },
      ondragover: (e) => {
        e.preventDefault();
        dropzone.classList.add('is-dragover');
      },
      ondragleave: () => dropzone.classList.remove('is-dragover'),
      ondrop: (e) => {
        e.preventDefault();
        dropzone.classList.remove('is-dragover');
        const files = e.dataTransfer && e.dataTransfer.files;
        if (files && files[0]) handleNamFile(files[0]);
      },
    }, ui.dropTitle, ui.dropSub);

    ui.namSelect = h('select.hx-amp-select', {
      'aria-label': 'Installed .nam Models',
      onchange: (e) => {
        selectCapture(state.namModels.find((m) => m.id === e.target.value));
        emitChange();
        render();
      },
    });
    ui.rescan = button('', 'Rescan Folder', () => refreshLibrary(true));
    ui.clearNam = button('', 'Clear .nam', () => {
      selectCapture(null);
      state.statusText = 'Returned to built-in ' + currentRig().name + ' preamp.';
      ui.rescan.focus(); // this button is about to disappear
      emitChange();
      render();
    });
    return h('div.hx-amp-card', null,
      h('div.hx-amp-card-head', null,
        h('span.hx-amp-card-title', null, 'Amp Captures (.nam) & Tone3000'),
        h('a.hx-amp-link', { href: TONE3000_URL, target: '_blank', rel: 'noopener noreferrer' }, 'Browse Tone3000 ↗')
      ),
      dropzone,
      h('div.hx-amp-row', null, ui.namSelect, ui.rescan, ui.clearNam)
    );
  }

  function buildToneMatchCard(refInput) {
    ui.matchPick = button('', 'Match Reference .wav…', () => { if (!state.busy) refInput.click(); }, { title: LIMITS.ref });
    ui.matchApply = button('.is-primary', 'Apply Match', applyToneMatch);
    ui.matchHint = h('div.hx-amp-tm-note', null, 'Choose a short guitar/bass reference clip. HypnoDAW measures its 5-band tone & crest factor and recommends a matching rig + gentle post-EQ without squashing your human pick dynamics.');
    ui.matchResult = h('div.hx-amp-tm-result');
    return h('div.hx-amp-tonematch', null,
      h('div.hx-amp-card-head', null,
        h('span.hx-amp-card-title', null, 'Tone Match from Reference (Dynamics-Safe)'),
        h('div.hx-amp-row', null, ui.matchPick, ui.matchApply)
      ),
      ui.matchHint,
      ui.matchResult
    );
  }

  function buildPanel() {
    const namInput = filePicker('Choose Neural Amp Modeler (.nam) file', '.nam,application/json', handleNamFile);
    const irInput = filePicker('Choose Cabinet IR (.wav) file', '.wav,audio/wav', handleIrFile);
    const refInput = filePicker('Choose Reference Audio (.wav) for Tone Match', '.wav,audio/wav', handleToneMatchFile);
    ui = {};
    ui.rigs = h('div.hx-amp-rigs', { role: 'group', 'aria-label': 'Curated Amp Rigs' });
    ui.status = h('span', { role: 'status', 'aria-live': 'polite' });
    ui.folder = h('span.hx-amp-folder');
    rootEl.replaceChildren(h('div.hx-amp-wrap', null,
      namInput, irInput, refInput,
      buildHead(),
      h('div.hx-amp-body', null,
        buildSource(),
        ui.rigs,
        buildFaceplate(),
        h('div.hx-amp-deck', null, buildCabCard(irInput), buildNamCard(namInput)),
        h('div.hx-amp-limits', null, LIMITS.all),
        buildToneMatchCard(refInput),
        h('div.hx-amp-status', null, ui.status, ui.folder)
      )
    ));
  }

  /* ---- Refresh: bring the existing elements in line with the state ---- */
  function refreshHead(capture) {
    setText(ui.source, state.namModel ? state.namModel.name : currentRig().name);
    ui.badge.hidden = !capture;
    if (capture) {
      setText(ui.badge, capture.label);
      setAttr(ui.badge, 'title', capture.reason);
      ui.badge.classList.toggle('is-neural', capture.neural);
    }
    setText(ui.audition, state.playing ? 'Stop Preview' : 'Audition Tone');
    ui.audition.classList.toggle('is-playing', state.playing);
    ui.audition.classList.toggle('is-primary', !state.playing);
    setAttr(ui.audition, 'aria-pressed', String(state.playing));
    setText(ui.bypass, state.bypass ? 'Bypass: DRY' : 'A/B Bypass');
    ui.bypass.classList.toggle('is-bypass-on', state.bypass);
    setAttr(ui.bypass, 'aria-pressed', String(state.bypass));
    [ui.audition, ui.matchPick].forEach((b) => setAttr(b, 'aria-disabled', String(state.busy)));
    refreshSource();
  }

  function refreshSource() {
    const hit = selectedClip();
    const noClip = whyNoClip();
    const noPrint = whyNoPrint();
    const clip = auditionsClip();
    // Not `disabled`: the tooltip and the keyboard must still reach a button that says what it is waiting for
    [[ui.fromClip, noClip], [ui.print, noPrint]].forEach(([b, why]) => {
      setAttr(b, 'aria-disabled', String(!!why || (b === ui.print && state.busy)));
      b.classList.toggle('is-unavailable', !!why);
    });
    setAttr(ui.fromClip, 'title', noClip || 'Audition “' + clipTitle(hit) + '”, up to its first ' + PREVIEW_CLIP_SEC + ' seconds');
    setAttr(ui.print, 'title', noPrint || 'Record this tone from “' + clipTitle(hit) +
      '” onto a new track. The original is never changed: its track is muted, and Undo brings it back');
    [[ui.fromClip, clip], [ui.fromRiff, !clip]].forEach(([b, on]) => {
      setAttr(b, 'aria-pressed', String(on));
      b.classList.toggle('is-on', on);
    });
    setText(ui.fromNote, clip ? '“' + clipTitle(hit) + '” on ' + (hit.track.name || 'this track')
      : noClip ? noClip + ' to hear your own part.' : 'Built-in phrase, not your song');
  }

  function refreshRigs() {
    setList(ui.rigs, state.presets.map((r) => [r.id, r.name, r.tagline || r.category]), ([id, name, tag]) =>
      h('button.hx-amp-rig-btn', {
        type: 'button',
        'data-rig': id,
        onclick: () => {
          selectCapture(null);
          loadRig(id);
        },
      },
        h('span.hx-amp-rig-name', null, name),
        h('span.hx-amp-rig-tag', null, tag)
      ));
    Array.from(ui.rigs.children).forEach((btn) => {
      const active = !state.namModel && btn.getAttribute('data-rig') === state.rigId;
      btn.classList.toggle('is-active', active);
      setAttr(btn, 'aria-pressed', String(active));
    });
  }

  function refreshLists() {
    const option = ([value, label]) => h('option', { value }, label);
    setList(ui.cabSelect, [
      ...state.cabs.map((c) => ['builtin:' + c.id, c.name]),
      ...state.userIrs.map((u) => ['user:' + u.id, 'IR · ' + u.name + ' (' + u.duration_ms + ' ms)']),
    ], option);
    ui.cabSelect.value = state.userIr ? 'user:' + state.userIr.id : 'builtin:' + state.cabId;

    setList(ui.namSelect, [
      ['', 'Built-in Analog Preamp (No .nam)'],
      ...state.namModels.map((m) => [m.id, m.name + ' (' + m.architecture + ')']),
    ], option);
    ui.namSelect.value = state.namModel ? state.namModel.id : '';
    ui.namSelect.hidden = !state.namModels.length;
  }

  function refreshCapture(capture) {
    const m = state.namModel;
    setText(ui.description, m
      ? m.name + ' (' + m.architecture + '). ' + capture.reason + ' Tone knobs & Human Touch stay live.'
      : currentRig().description);
    setText(ui.dropTitle, m ? 'Active: ' + m.name : 'Drop .nam Capture Here');
    setText(ui.dropSub, m
      ? capture.label + ' · ' + m.architecture + ' · Click to swap'
      : 'Open Neural Amp Modeler (.nam) · Saved to ' + shortPath(state.directories.tone3000_dir));
    ui.clearNam.hidden = !m;
  }

  function refreshToneMatch() {
    const tm = state.toneMatch;
    ui.matchApply.hidden = !tm;
    ui.matchHint.hidden = !!tm;
    ui.matchResult.hidden = !tm;
    setList(ui.matchResult, tm ? [tm] : [], () => h('div', null,
      h('div.hx-amp-tm-note', null,
        h('strong', null, 'Recommended: ' + tm.recommended_rig.name + ' (' + percent(tm.recommended_rig.confidence) + ') · '),
        tm.human_dynamics_note
      ),
      h('div.hx-amp-tm-bands', null,
        (tm.post_eq || []).map((b) =>
          h('div.hx-amp-tm-band', null,
            h('span.hx-amp-tm-band-name', null, b.band.replace('_', ' ')),
            h('span.hx-amp-tm-band-val', null, (b.gain_db > 0 ? '+' : '') + b.gain_db.toFixed(1) + ' dB')
          )
        )
      )
    ));
  }

  function render() {
    if (!rootEl) return;
    rootEl.classList.toggle('is-bypassed', state.bypass);
    rootEl.hidden = !state.open;
    if (!state.open) return;
    if (!ui) buildPanel();
    const capture = captureMode();
    refreshHead(capture);
    refreshRigs();
    refreshLists();
    refreshCapture(capture);
    refreshToneMatch();
    PARAM_KEYS.forEach(updateParam);
    setText(ui.status, state.statusText);
    setText(ui.folder, 'Drop folder: ' + shortPath(state.directories.tone3000_dir));
  }

  /* ---- Mounting ---- */
  function dropRoot() {
    if (rootEl) rootEl.remove();
    rootEl = null;
    ui = null;
  }

  function createRoot(parent, inline) {
    dropRoot();
    state.inline = inline;
    rootEl = h('section#hxAmpModeler.hx-amp-drawer' + (inline ? '.is-inline' : ''), {
      role: inline ? 'region' : 'dialog',
      'aria-modal': inline ? null : 'false',
      'aria-label': 'HypnoDAW Amp & Tone Studio',
    });
    parent.appendChild(rootEl);
  }

  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || e.defaultPrevented || !state.open || state.inline) return;
    if (HX.modalOpen && HX.modalOpen()) return;     // a dialog over this drawer closes first
    if (HX.noEngineScreen && HX.noEngineScreen()) return;
    if (HX.topMenuOpen && HX.topMenuOpen()) return; // and the menu over it
    close();
  });

  function open() {
    // A panel already mounted in the page opens where it is
    if (!rootEl || !rootEl.isConnected) createRoot(document.body, false);
    if (!state.inline) {
      if (HX.closeOtherStudioDrawers) HX.closeOtherStudioDrawers('ampModeler');
      if (!state.open) opener = document.activeElement;
    }
    state.open = true;
    render();
    // The title: read out by a screen reader, Tab goes on from there, and Space still plays the song
    if (!state.inline) ui.title.focus({ preventScroll: true });
    refreshLibrary(false);
  }

  function hasFocus() {
    let n = document.activeElement;
    while (n && n !== rootEl) n = n.parentNode;
    return !!n;
  }

  function close() {
    const hadFocus = !state.inline && state.open && hasFocus();
    stopPreview();
    state.open = false;
    render();
    if (hadFocus && opener && opener.isConnected && typeof opener.focus === 'function') opener.focus();
  }

  function toggle() {
    if (state.open) close();
    else open();
  }

  function mount(containerEl) {
    if (!containerEl) return;
    if (!rootEl || rootEl.parentNode !== containerEl) createRoot(containerEl, true);
    state.open = true;
    render();
    refreshLibrary(false);
  }

  function unmount() {
    stopPreview();
    dropRoot();
    state.open = false;
    state.inline = false;
  }

  function getState() {
    return {
      open: state.open,
      inline: !!state.inline,
      rigId: state.rigId,
      cabId: state.userIr ? state.userIr.id : state.cabId,
      userIrId: state.userIr ? state.userIr.id : null,
      userIrPath: state.userIr ? state.userIr.path : null,
      namModel: state.namModel ? Object.assign({}, state.namModel) : null,
      bypass: state.bypass,
      params: Object.assign({}, state.params, { bypass: state.bypass }),
      postEq: state.postEq ? state.postEq.slice() : null,
    };
  }

  function setParams(partial) {
    if (!partial || typeof partial !== 'object') return;
    if ('bypass' in partial) setBypass(partial.bypass);
    PARAM_KEYS.forEach((k) => storeParam(k, partial[k]));
    emitChange();
    render();
  }

  HX.ampModeler = {
    open,
    close,
    toggle,
    mount,
    unmount,
    loadRig,
    getState,
    setParams,
    refreshLibrary,
    cabResponse,
  };
})();
