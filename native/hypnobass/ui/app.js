import { HB_PARAM_IDS, HB_PARAM_DEFAULTS, HB_PARAM_META } from "./params_gen.js";
import { HB_BANK } from "../presets/dist/hb_presets.js";
import { DJ_FX_CHAINS } from "../presets/djfx_presets.js";
import { BUNDLED_MIDIS, MidiStudyPlayer, parseMidiBinary } from "./midi-player.js";

const IS_NATIVE = Boolean(window.__HYPNOBASS_NATIVE__ && window.webkit?.messageHandlers?.hypnobass);
const SECTION_NAMES = ["INTRO", "BUILD", "DROP A", "SWITCH-UP", "BREAKDOWN"];
const LFO_MULT = [0.25, 0.5, 1, 2, 3, 4, 6, 8];
const KICK_PATS  = [0x4001,0x4001,0x0001,0x4001,0x2041,0x4001,0x8001,0x2001,0x4001,0x4081,0x0481,0x0401,0x0401,0x1111,0x1111,0x1111,0x0001];
const SNARE_PATS = [0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x1010,0x0100,0x1010,0x1010,0x1010,0x0100];
const HAT_PATS   = [0x5555,0x5555,0x1111,0x5555,0xD555,0x5555,0x2449,0x5555,0x5555,0x5555,0xFFFF,0x5555,0xF575,0x4444,0x4444,0xEEEE,0x5555];
let drumBar = 0;

let state = { ...HB_PARAM_DEFAULTS };
let currentSceneIdx = 1, currentPresetIdx = 5, bpm = 140;
let ctx = null, masterGain, analyser, djFilter, djDrive, djDelay, djDelayFb, djWash, djWashGain;
let drumTimer = null, drumStep = 0, riserU = 0, clipTimer = null, clipStep = 0, clipPlaying = false;
let nextNoteId = 100;
const activeVoices = new Map();
const voiceMPE = new Map(); // per-voice {note, noteId, ch, glide, slide, press} (fixes P0 #5 & #14!)
const knobUpdaters = new Map(); // key -> Set<fn> (supports Push 3 OLED mirrors + Full Synth knobs simultaneously!)
const selectUpdaters = new Map(); // key -> Set<fn>
let liveMPE = { strike: 0, glide: 0.5, slide: 0.5, press: 0 };
let liveNativeScope = null;
let liveNativeWobble = 0.5;
let activePushBank = 0;

function addUpdater(map, key, fn) {
  if (!map.has(key)) map.set(key, new Set());
  map.get(key).add(fn);
}

const PUSH3_BANKS = [
  { name: "1: Main", slots: [
    { key: "macro.1", lbl: "WOBBLE", color: "#00F0FF", cc: "CC20" },
    { key: "macro.2", lbl: "GROWL",  color: "#D946EF", cc: "CC21" },
    { key: "macro.5", lbl: "RATE",   color: "#39FF14", cc: "CC22", fmt: fmtFeelRate },
    { key: "macro.6", lbl: "VOWEL",  color: "#F59E0B", cc: "CC23" },
    { key: "macro.4", lbl: "GRIT",   color: "#F43F5E", cc: "CC24" },
    { key: "macro.7", lbl: "METAL",  color: "#06B6D4", cc: "CC25" },
    { key: "macro.8", lbl: "DROP",   color: "#A855F7", cc: "CC26" },
    { key: "macro.3", lbl: "SPACE",  color: "#22D3EE", cc: "CC27" },
  ]},
  { name: "2: Wobble", slots: [
    { key: "dub.mode",       lbl: "MODE",   color: "#F43F5E", cc: "P2-1" },
    { key: "dub.feel_lock",  lbl: "FEEL",   color: "#39FF14", cc: "P2-2" },
    { key: "dub.mseg_shape", lbl: "CURVE",  color: "#D946EF", cc: "P2-3" },
    { key: "lfo1.div",       lbl: "LFO1",   color: "#00F0FF", cc: "P2-4" },
    { key: "lfo1.to_cut",    lbl: "->CUT",  color: "#39FF14", cc: "P2-5" },
    { key: "lfo1.to_wt",     lbl: "->WT",   color: "#D946EF", cc: "P2-6" },
    { key: "dub.lfo2_div",   lbl: "LFO2",   color: "#F59E0B", cc: "P2-7" },
    { key: "dub.lfo2_amt",   lbl: "LFO2%",  color: "#06B6D4", cc: "P2-8" },
  ]},
  { name: "3: Osc", slots: [
    { key: "osc1.wt",        lbl: "WT BNK", color: "#00F0FF", cc: "P3-1" },
    { key: "osc1.pos",       lbl: "WT POS", color: "#D946EF", cc: "P3-2" },
    { key: "osc1.warp_mode", lbl: "WARP",   color: "#F43F5E", cc: "P3-3" },
    { key: "osc1.warp_amt",  lbl: "WRP %",  color: "#F43F5E", cc: "P3-4" },
    { key: "osc2.ratio",     lbl: "FM RAT", color: "#00F0FF", cc: "P3-5", fmt: v => `${v.toFixed(1)}x` },
    { key: "osc2.fb",        lbl: "FM FB",  color: "#F59E0B", cc: "P3-6" },
    { key: "sub.level",      lbl: "SUB LV", color: "#39FF14", cc: "P3-7" },
    { key: "dub.sub_drive",  lbl: "SUB DR", color: "#F59E0B", cc: "P3-8" },
  ]},
  { name: "4: Filter", slots: [
    { key: "flt.type",       lbl: "FLT 1",  color: "#39FF14", cc: "P4-1" },
    { key: "flt.cutoff",     lbl: "CUT 1",  color: "#39FF14", cc: "P4-2", fmt: v => `${Math.round(v)}Hz` },
    { key: "flt.res",        lbl: "RES 1",  color: "#F43F5E", cc: "P4-3" },
    { key: "flt.drive",      lbl: "DRV 1",  color: "#F59E0B", cc: "P4-4" },
    { key: "dub.flt2_type",  lbl: "FLT 2",  color: "#D946EF", cc: "P4-5" },
    { key: "dub.flt2_cutoff",lbl: "CUT 2",  color: "#D946EF", cc: "P4-6", fmt: v => `${Math.round(v)}Hz` },
    { key: "dub.flt2_res",   lbl: "RES 2",  color: "#F43F5E", cc: "P4-7" },
    { key: "flt.keytrack",   lbl: "KEYTRK", color: "#00F0FF", cc: "P4-8" },
  ]},
  { name: "5: FX", slots: [
    { key: "fx.dist_mode",   lbl: "DIST",   color: "#F43F5E", cc: "P5-1" },
    { key: "fx.dist_drive",  lbl: "DRIVE",  color: "#F43F5E", cc: "P5-2" },
    { key: "dub.mb_dist",    lbl: "MB DST", color: "#F59E0B", cc: "P5-3" },
    { key: "dub.yoi_crush",  lbl: "YOI SR", color: "#D946EF", cc: "P5-4" },
    { key: "fx.disp_amt",    lbl: "DISPRS", color: "#00F0FF", cc: "P5-5" },
    { key: "dub.freq_shift", lbl: "BODE",   color: "#06B6D4", cc: "P5-6", fmt: v => `${Math.round(v)}Hz` },
    { key: "dub.riddim_room",lbl: "ROOM",   color: "#A855F7", cc: "P5-7" },
    { key: "fx.ott_depth",   lbl: "OTT",    color: "#39FF14", cc: "P5-8" },
  ]},
  { name: "6: DJ Dub", slots: [
    { key: "dj.k4_amt",      lbl: "DUB %",  color: "#39FF14", cc: "P6-1" },
    { key: "dj.dub_style",   lbl: "STYLE",  color: "#F43F5E", cc: "P6-2" },
    { key: "dj.dub_rate",    lbl: "RATE",   color: "#00F0FF", cc: "P6-3" },
    { key: "dj.dub_shape",   lbl: "CURVE",  color: "#D946EF", cc: "P6-4" },
    { key: "dj.dub_disp",    lbl: "DISPRS", color: "#06B6D4", cc: "P6-5" },
    { key: "dj.dub_ott",     lbl: "DJ OTT", color: "#39FF14", cc: "P6-6" },
    { key: "dj.dub_metal",   lbl: "METAL",  color: "#F59E0B", cc: "P6-7" },
    { key: "dj.dub_target",  lbl: "TARGET", color: "#A855F7", cc: "P6-8" },
  ]},
];

function fmtFeelRate(v) {
  const feel = Math.round(state["dub.feel_lock"] || 0);
  const str = ["1/1", "1/2", "1/4", "1/8", "1/16", "1/32"];
  const trp = ["1/2T", "1/4T", "1/8T", "1/16T"];
  const dot = ["1/2D", "1/4D", "1/8D", "1/16D"];
  const all = ["1/1", "1/2", "1/4", "1/4T", "1/8", "1/8T", "1/16", "1/16T", "1/32"];
  const tbl = feel === 1 ? trp : (feel === 2 ? dot : (feel === 3 ? all : str));
  return tbl[Math.min(tbl.length - 1, Math.floor(Math.max(0, Math.min(0.9999, v)) * tbl.length))];
}

function postNative(msg) { if (IS_NATIVE) window.webkit.messageHandlers.hypnobass.postMessage(msg); }

// Single unified param setter — guarantees 100% UI <-> DSP sync (fixes P0 #3 & #4!)
function setParam(key, val, pushToNative = true) {
  const id = HB_PARAM_IDS[key];
  if (id === undefined) return;
  const meta = HB_PARAM_META[id];
  const raw = Math.max(meta.min, Math.min(meta.max, Number(val)));
  const v = meta.stepped ? Math.round(raw) : raw;
  state[key] = v;
  if (knobUpdaters.has(key)) knobUpdaters.get(key).forEach(fn => fn(v));
  if (selectUpdaters.has(key)) selectUpdaters.get(key).forEach(fn => fn(v));
  if (key === "dub.feel_lock") {
    document.querySelectorAll(".feel-btn").forEach(b => b.classList.toggle("active", Number(b.dataset.feel) === Math.round(v)));
    if (knobUpdaters.has("macro.5")) knobUpdaters.get("macro.5").forEach(fn => fn(state["macro.5"]));
  }
  if (key === "dub.midi_auto") {
    const b = document.getElementById("btn-midi-auto");
    if (b) b.classList.toggle("active", v > 0.5);
  }
  if (key === "dub.push_cc") {
    const chk = document.getElementById("push-cc-chk");
    if (chk) chk.checked = v > 0.5;
  }
  if (key === "dj.dub_disp" || key === "dj.dub_ott" || key === "dj.dub_metal") {
    const mapId = { "dj.dub_disp": "dj-dub-disp", "dj.dub_ott": "dj-dub-ott", "dj.dub_metal": "dj-dub-metal" }[key];
    const el = document.getElementById(mapId);
    if (el) el.value = String(v);
  }
  if (pushToNative) postNative({ type: "param", id, value: v });
  if (!IS_NATIVE && key.startsWith("dj.")) applyDJ();
}

// Native state pull on editor open (fixes P0 #2 — never overwrites saved DAW patch!)
window.__hbApplyNativeState = (arr) => {
  if (!Array.isArray(arr)) return;
  for (let i = 0; i < arr.length && i < HB_PARAM_META.length; i++) {
    setParam(HB_PARAM_META[i].key, arr[i], false);
  }
  document.getElementById("lumi-badge").classList.toggle("hidden", Math.round(state["mpe.profile"]) !== 1);
  document.getElementById("sub-lock").checked = state["mpe.sub_lock"] > 0.5;
  document.getElementById("sub-direct").checked = state["sub.direct"] > 0.5;
};

window.__hbNativeTick = (pl, pr, ru, sec, energy, wob, sc) => {
  document.getElementById("riser-prog").style.width = `${Math.min(100, ru * 100)}%`;
  const badge = document.getElementById("cond-section-badge");
  if (badge && SECTION_NAMES[sec]) badge.textContent = `${SECTION_NAMES[sec]} · ${Math.round(energy * 100)}%`;
  if (typeof wob === "number") liveNativeWobble = wob;
  if (Array.isArray(sc)) liveNativeScope = sc;
};

// ---- Web Audio Fallback Engine (browser standalone mode) ----
function ensureAudio() {
  if (IS_NATIVE) return;
  if (ctx) { if (ctx.state === "suspended") ctx.resume(); return; }
  ctx = new (window.AudioContext || window.webkitAudioContext)();
  masterGain = ctx.createGain(); masterGain.gain.value = 0.72;
  djDrive = ctx.createWaveShaper(); djDrive.curve = makeDistCurve(0);
  djFilter = ctx.createBiquadFilter(); djFilter.type = "lowpass"; djFilter.frequency.value = 18000;
  djDelay = ctx.createDelay(2.0); djDelay.delayTime.value = 60 / bpm * 0.5;
  djDelayFb = ctx.createGain(); djDelayFb.gain.value = 0.45;
  const djDelayMix = ctx.createGain(); djDelayMix.gain.value = 0;
  djWash = ctx.createConvolver(); djWash.buffer = makeImpulse(ctx, 2.4, 2.4);
  djWashGain = ctx.createGain(); djWashGain.gain.value = 0;
  analyser = ctx.createAnalyser(); analyser.fftSize = 256;
  masterGain.connect(djDrive); djDrive.connect(djFilter); djFilter.connect(analyser);
  djFilter.connect(djDelay); djDelay.connect(djDelayFb); djDelayFb.connect(djDelay);
  djDelay.connect(djDelayMix); djDelayMix.connect(analyser); djDelay._mix = djDelayMix;
  djFilter.connect(djWash); djWash.connect(djWashGain); djWashGain.connect(analyser);
  analyser.connect(ctx.destination);
}
function makeDistCurve(amount) {
  const n = 256, c = new Float32Array(n), k = 1 + amount * 26;
  for (let i = 0; i < n; i++) c[i] = Math.tanh(((i * 2) / n - 1) * k);
  return c;
}
function makeImpulse(ac, dur, decay) {
  const len = Math.floor(ac.sampleRate * dur), buf = ac.createBuffer(2, len, ac.sampleRate);
  for (let ch = 0; ch < 2; ch++) {
    const d = buf.getChannelData(ch);
    for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, decay);
  }
  return buf;
}
function midiToHz(m) { return 440 * Math.pow(2, (m - 69) / 12); }

function applyDJ() {
  if (!ctx) return;
  const now = ctx.currentTime;
  djDrive.curve = makeDistCurve(state["dj.drive"] || 0);
  const f = state["dj.filter"] || 0;
  if (f < -0.02) { djFilter.type = "lowpass"; djFilter.frequency.setTargetAtTime(120 * Math.pow(150, 1 + f), now, 0.02); }
  else if (f > 0.02) { djFilter.type = "highpass"; djFilter.frequency.setTargetAtTime(40 * Math.pow(160, f), now, 0.02); }
  else { djFilter.type = "lowpass"; djFilter.frequency.setTargetAtTime(18000, now, 0.02); }
  djDelay._mix.gain.setTargetAtTime((state["dj.echo"] || 0) * 0.65, now, 0.02);
  djWashGain.gain.setTargetAtTime((state["dj.wash"] || 0) * 0.7, now, 0.02);
}

// ---- Polyphonic MPE Note Handlers (Exact noteId + per-voice state, fixes P0 #5 & #14!) ----
function noteOn(keyId, midiNote, vel = 0.9, slide = 0.5, press = 0.0, ch = 1) {
  if (voiceMPE.has(keyId)) noteOff(keyId);
  const noteId = nextNoteId++;
  voiceMPE.set(keyId, { note: midiNote, noteId, ch, glide: 0, slide, press });
  liveMPE.strike = vel; liveMPE.slide = slide; liveMPE.press = press;
  if (IS_NATIVE) {
    postNative({ type: "noteOn", ch, note: midiNote, vel, id: noteId });
    postNative({ type: "mpe", ch, note: midiNote, id: noteId, glide: 0, slide, press });
    return;
  }
  ensureAudio();
  const now = ctx.currentTime;
  const baseHz = midiToHz(midiNote + (state["osc1.oct"] || -1) * 12 + (state["dj.pitch"] || 0));
  const subHz  = midiToHz(midiNote + (state["sub.oct"] || -1) * 12 + (state["dj.pitch"] || 0));
  const osc1 = ctx.createOscillator();
  osc1.type = state["osc1.wt"] === 4 || state["osc1.wt"] === 11 ? "square" : state["osc1.wt"] === 0 ? "triangle" : "sawtooth";
  osc1.frequency.setValueAtTime(baseHz, now);
  if (state["env3.pitch_amt"]) {
    osc1.frequency.setValueAtTime(baseHz * Math.pow(2, state["env3.pitch_amt"] / 12), now);
    osc1.frequency.exponentialRampToValueAtTime(Math.max(20, baseHz), now + (state["env3.pitch_dec"] || 0.045));
  }
  const osc2 = ctx.createOscillator(); osc2.type = "sine";
  osc2.frequency.setValueAtTime(baseHz * (state["osc2.ratio"] || 2), now);
  const fmGain = ctx.createGain(); fmGain.gain.setValueAtTime(baseHz * (state["osc1.warp_amt"] || 0.4) * 2.2, now);
  osc2.connect(fmGain); fmGain.connect(osc1.frequency);
  const subOsc = ctx.createOscillator(); subOsc.type = "sine"; subOsc.frequency.setValueAtTime(subHz, now);
  const subGain = ctx.createGain(); subGain.gain.value = (state["sub.level"] ?? 0.72) * 0.55;
  const flt = ctx.createBiquadFilter();
  flt.type = state["flt.type"] === 3 ? "bandpass" : state["flt.type"] === 7 ? "notch" : "lowpass";
  flt.frequency.setValueAtTime(Math.min(18000, state["flt.cutoff"] || 650), now);
  flt.Q.setValueAtTime(1 + (state["flt.res"] || 0.38) * 16, now);
  const lfo = ctx.createOscillator();
  lfo.type = state["lfo1.shape"] === 2 ? "sawtooth" : state["lfo1.shape"] === 4 ? "square" : "sine";
  lfo.frequency.setValueAtTime((bpm / 60) * LFO_MULT[Math.round(state["lfo1.div"] || 3)], now);
  const lfoCut = ctx.createGain(); lfoCut.gain.setValueAtTime((state["flt.cutoff"] || 650) * Math.abs(state["lfo1.to_cut"] || 0.55) * 1.8, now);
  lfo.connect(lfoCut); lfoCut.connect(flt.frequency);
  const vDist = ctx.createWaveShaper(); vDist.curve = makeDistCurve(state["fx.dist_drive"] || 0.45);
  const amp = ctx.createGain(); amp.gain.setValueAtTime(0.0001, now);
  amp.gain.linearRampToValueAtTime(0.32 * (0.4 + 0.6 * vel), now + (state["env1.atk"] || 0.006));
  const hcMix = state["fx.hc_mix"] || 0;
  let lastNode = vDist;
  const extraStop = [];
  if (hcMix > 0.01) {
    const hcDel = ctx.createDelay(0.1);
    hcDel.delayTime.setValueAtTime(Math.max(0.0004, (state["fx.hc_delay"] || 4.2) / 1000), now);
    const hcAp = ctx.createBiquadFilter(); hcAp.type = "allpass";
    hcAp.frequency.setValueAtTime(110 * Math.pow(52, state["fx.hc_phase"] ?? 0.35), now);
    hcAp.Q.setValueAtTime(1 + ((state["fx.hc_width"] || 16) / 24) * 8, now);
    const hcFb = ctx.createGain(); hcFb.gain.setValueAtTime(Math.max(-0.88, Math.min(0.88, state["fx.hc_fb"] ?? 0.72)), now);
    const hcLfoG = ctx.createGain(); hcLfoG.gain.setValueAtTime((state["fx.hc_delay"] || 4.2) * 0.00045 * Math.abs(state["fx.hc_lfo_amt"] ?? 0.65), now);
    lfo.connect(hcLfoG); hcLfoG.connect(hcDel.delayTime);
    const hcWet = ctx.createGain(); hcWet.gain.setValueAtTime(hcMix, now);
    const hcDry = ctx.createGain(); hcDry.gain.setValueAtTime(1 - hcMix, now);
    const hcSum = ctx.createGain();
    vDist.connect(hcDry); hcDry.connect(hcSum);
    vDist.connect(hcDel); hcDel.connect(hcAp); hcAp.connect(hcFb); hcFb.connect(hcDel);
    const stretchHz = Math.abs(state["fx.hc_stretch"] || 0);
    if (stretchHz > 0.5) {
      const rmOsc = ctx.createOscillator(); rmOsc.type = "sine"; rmOsc.frequency.setValueAtTime(stretchHz, now);
      const rmNode = ctx.createGain(); rmNode.gain.value = 0;
      rmOsc.connect(rmNode.gain); hcAp.connect(rmNode); rmNode.connect(hcWet);
      rmOsc.start(now); extraStop.push(rmOsc);
    } else {
      hcAp.connect(hcWet);
    }
    hcWet.connect(hcSum);
    lastNode = hcSum;
  }
  osc1.connect(flt); flt.connect(vDist); lastNode.connect(amp);
  subOsc.connect(subGain); subGain.connect(amp); amp.connect(masterGain);
  osc1.start(now); osc2.start(now); subOsc.start(now); lfo.start(now);
  activeVoices.set(keyId, { osc1, osc2, subOsc, lfo, flt, fmGain, amp, baseHz, subHz, extraStop });
}

function updateVoiceMPE(keyId, patch) {
  const vm = voiceMPE.get(keyId);
  if (!vm) return;
  if (patch.glide !== undefined) vm.glide = patch.glide;
  if (patch.slide !== undefined) vm.slide = patch.slide;
  if (patch.press !== undefined) vm.press = patch.press;
  liveMPE.glide = 0.5 + vm.glide / 24; liveMPE.slide = vm.slide; liveMPE.press = vm.press;
  if (IS_NATIVE) {
    postNative({ type: "mpe", ch: vm.ch, note: vm.note, id: vm.noteId, glide: vm.glide, slide: vm.slide, press: vm.press });
    return;
  }
  const v = activeVoices.get(keyId);
  if (!v || !ctx) return;
  const prof = Math.round(state["mpe.profile"]);
  let g = vm.glide, sl = vm.slide, pr = vm.press;
  if (prof === 0) { g = Math.abs(g) < 0.15 ? 0 : g; sl = Math.max(0, Math.min(1, (sl - 0.05) / 0.9)); }
  else if (prof === 1) { g *= 2.0; pr = Math.pow(Math.max(0, Math.min(1, (pr - 0.05) / 0.95)), 1.6); sl = pr; }
  const now = ctx.currentTime;
  const f1 = v.baseHz * Math.pow(2, g / 12);
  v.osc1.frequency.setTargetAtTime(Math.max(20, f1), now, 0.004);
  if (state["mpe.sub_lock"] < 0.5) v.subOsc.frequency.setTargetAtTime(Math.max(20, v.subHz * Math.pow(2, g / 12)), now, 0.004);
  const fc = Math.max(40, Math.min(18000, (state["flt.cutoff"] || 650) * Math.pow(2, (sl - 0.5) * 3.5 + pr * 3.0)));
  v.flt.frequency.setTargetAtTime(fc, now, 0.010);
  v.fmGain.gain.setTargetAtTime(f1 * ((state["osc1.warp_amt"] || 0.4) + pr * 0.7) * 2.5, now, 0.010);
}

function noteOff(keyId) {
  const vm = voiceMPE.get(keyId);
  if (vm) {
    if (IS_NATIVE) postNative({ type: "noteOff", ch: vm.ch, note: vm.note, id: vm.noteId });
    voiceMPE.delete(keyId);
  }
  const v = activeVoices.get(keyId);
  if (!v || !ctx) return;
  const now = ctx.currentTime;
  v.amp.gain.cancelScheduledValues(now);
  v.amp.gain.setTargetAtTime(0.0001, now, 0.04);
  setTimeout(() => { try { v.osc1.stop(); v.osc2.stop(); v.subOsc.stop(); v.lfo.stop(); (v.extraStop || []).forEach(n => n.stop()); } catch {} }, 180);
  activeVoices.delete(keyId);
}

// ---- Web Audio Drum Loop (browser mode only; native uses C99 8-lane drums) ----
function triggerKick(isUc = false) {
  ensureAudio(); const now = ctx.currentTime, o = ctx.createOscillator(), g = ctx.createGain(), lvl = state["drum.level"];
  o.frequency.setValueAtTime(isUc ? 240 : 210, now); o.frequency.exponentialRampToValueAtTime(isUc ? 54.1 : 48, now + 0.028);
  g.gain.setValueAtTime(0.88 * lvl, now); g.gain.exponentialRampToValueAtTime(0.001, now + (isUc ? 0.16 : 0.22));
  o.connect(g); g.connect(analyser); o.start(now); o.stop(now + 0.24);
  const sc = state["drum.sc_duck"];
  if (sc > 0.01) { masterGain.gain.cancelScheduledValues(now); masterGain.gain.setValueAtTime(0.72 * (1 - sc * 0.85), now); masterGain.gain.exponentialRampToValueAtTime(0.72, now + 0.13); }
}
function triggerSnare(isUc = false) {
  ensureAudio(); const now = ctx.currentTime, lvl = state["drum.level"];
  const o = ctx.createOscillator(), og = ctx.createGain();
  o.frequency.setValueAtTime(isUc ? 420 : 380, now); o.frequency.exponentialRampToValueAtTime(isUc ? 238 : 195, now + 0.018);
  og.gain.setValueAtTime((isUc ? 0.78 : 0.65) * lvl, now); og.gain.exponentialRampToValueAtTime(0.001, now + 0.13);
  o.connect(og); og.connect(analyser); o.start(now); o.stop(now + 0.15);
  const buf = ctx.createBuffer(1, Math.floor(ctx.sampleRate * 0.2), ctx.sampleRate), d = buf.getChannelData(0);
  for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  const ns = ctx.createBufferSource(); ns.buffer = buf;
  const hp = ctx.createBiquadFilter(); hp.type = "highpass"; hp.frequency.value = isUc ? 1800 : 1400;
  const ng = ctx.createGain(); ng.gain.setValueAtTime((isUc ? 0.68 : 0.55) * lvl, now); ng.gain.exponentialRampToValueAtTime(0.001, now + 0.18);
  ns.connect(hp); hp.connect(ng); ng.connect(analyser); ns.start(now);
}
function triggerHat() {
  ensureAudio(); const now = ctx.currentTime, lvl = state["drum.level"];
  const buf = ctx.createBuffer(1, Math.floor(ctx.sampleRate * 0.05), ctx.sampleRate), d = buf.getChannelData(0);
  for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  const ns = ctx.createBufferSource(); ns.buffer = buf;
  const hp = ctx.createBiquadFilter(); hp.type = "highpass"; hp.frequency.value = 6800;
  const ng = ctx.createGain(); ng.gain.setValueAtTime(0.24 * lvl, now); ng.gain.exponentialRampToValueAtTime(0.001, now + 0.045);
  ns.connect(hp); hp.connect(ng); ng.connect(analyser); ns.start(now);
}
function startBrowserDrums() {
  if (IS_NATIVE) return;
  ensureAudio(); clearInterval(drumTimer);
  drumTimer = setInterval(() => {
    if (state["drum.play"] < 0.5 && state["auto.on"] < 0.5) return;
    const g = Math.min(16, Math.round(state["auto.on"] > 0.5 ? state["auto.vibe"] : state["drum.genre"]));
    const bit = 1 << (drumStep & 15);
    const isUc = g === 16;
    const kPat = (isUc && (drumBar & 3) === 3) ? 0x1151 : KICK_PATS[g];
    const sPat = (isUc && (drumBar & 3) === 3) ? 0x5100 : SNARE_PATS[g];
    if (kPat & bit) triggerKick(isUc);
    if (sPat & bit) triggerSnare(isUc);
    if (HAT_PATS[g] & bit) triggerHat();
    if (state["riser.trig"] > 0.5) {
      riserU += 1 / 64;
      document.getElementById("riser-prog").style.width = `${Math.min(100, riserU * 100)}%`;
      if (riserU > 0.5 && (drumStep % (riserU > 0.75 ? 1 : 2) === 0)) triggerSnare(isUc);
      if (riserU >= 1) { riserU = 0; setParam("riser.trig", 0); document.getElementById("btn-riser").classList.remove("on"); document.getElementById("riser-prog").style.width = "0%"; triggerKick(isUc); }
    }
    drumStep = (drumStep + 1) & 15;
    if (drumStep === 0) drumBar = (drumBar + 1) & 3;
  }, (60 / bpm / 4) * 1000);
}

// ---- Knob Factory ----
/* Click a knob's number to type a value. What is typed is read the way the knob shows it ("-3.5", "1.2k", "40 %", "HP 20").
 * The same text stands in the windows of HypnoBass, The Hypnotizer and the rack plug-ins. */
function valueFromText(text, min, max, fmt) {
  const typed = String(text).trim().toLowerCase().replace('\u2212', '-');
  const num = (t) => {
    const m = /(-?\d+(?:[.,]\d+)?)\s*(k?)/.exec(t);
    return m ? parseFloat(m[1].replace(',', '.')) * (m[2] ? 1000 : 1) : NaN;
  };
  const word = (/^[a-z]+/.exec(typed) || [''])[0], want = num(typed), N = 4000;
  let same = [], close = [], err = Infinity;
  for (let i = 0; i <= N; i++) {
    const v = min + (max - min) * i / N, shown = String(fmt(v)).toLowerCase();
    if (shown === typed) same.push(v);
    if (typed.includes('/') || !Number.isFinite(want) || (word && !shown.startsWith(word))) continue;
    let n = num(shown);
    if (!Number.isFinite(n)) continue;
    if (!word && v < 0 && n > 0) n = -n;
    const e = Math.abs(n - want);
    if (e < err - 1e-9) { err = e; close = [v]; } else if (e <= err + 1e-9) close.push(v);
  }
  const hit = same.length ? same : close;
  if (!hit.length) return null;
  if (!word && !typed.includes('/') && want >= min && want <= max && Math.abs(num(String(fmt(want))) - want) <= err + 1e-9) return want;
  if (hit[0] <= min) return min;
  return hit[hit.length - 1] >= max ? max : hit[hit.length >> 1];
}
function typeableValue(el, label, min, max, fmt, commit) {
  el.title = 'Click to type a value';
  el.style.cursor = 'text';
  el.addEventListener('pointerdown', (e) => e.stopPropagation());
  el.addEventListener('dblclick', (e) => e.stopPropagation());
  el.addEventListener('click', () => {
    if (el.style.display === 'none') return;
    const box = document.createElement('input');
    box.type = 'text'; box.className = 'knob-type'; box.value = el.textContent; box.maxLength = 16; box.spellcheck = false;
    box.setAttribute('aria-label', label);
    const before = box.value;
    let done = false;
    const close = (keep) => {
      if (done) return;
      done = true;
      const v = keep && box.value !== before ? valueFromText(box.value, min, max, fmt) : null;
      box.remove();
      el.style.display = '';
      if (v !== null) commit(v);
    };
    ['pointerdown', 'dblclick', 'click', 'keyup'].forEach((t) => box.addEventListener(t, (e) => e.stopPropagation()));
    box.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Enter') close(true); else if (e.key === 'Escape') close(false);
    });
    box.addEventListener('blur', () => close(true));
    el.style.display = 'none';
    el.after(box);
    box.focus(); box.select();
  });
}
function makeKnob(container, key, label, ringColor, fmt) {
  const meta = HB_PARAM_META[HB_PARAM_IDS[key]];
  const min = meta.min, max = meta.max, def = meta.def;
  const wrap = document.createElement("div"); wrap.className = "knob-unit";
  wrap.innerHTML = `<svg class="knob-svg" width="48" height="48" viewBox="0 0 56 56">
    <circle cx="28" cy="28" r="23" fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="3" stroke-dasharray="108 40" transform="rotate(135 28 28)"/>
    <circle class="mod-ring" cx="28" cy="28" r="23" fill="none" stroke="${ringColor}" stroke-width="2.5" stroke-linecap="round" stroke-dasharray="0 150" transform="rotate(135 28 28)"/>
    <circle cx="28" cy="28" r="17" fill="#141a29" stroke="rgba(255,255,255,0.16)" stroke-width="1.2"/>
    <line class="ptr" x1="28" y1="28" x2="28" y2="14" stroke="#e6ecff" stroke-width="2.2" stroke-linecap="round"/>
  </svg><span class="knob-lbl">${label}</span><span class="knob-val"></span>`;
  const ptr = wrap.querySelector(".ptr"), ring = wrap.querySelector(".mod-ring"), vEl = wrap.querySelector(".knob-val");
  let cur = state[key];
  const render = (v) => {
    cur = Math.max(min, Math.min(max, v));
    const norm = (cur - min) / (max - min || 1);
    ptr.setAttribute("transform", `rotate(${-135 + norm * 270} 28 28)`);
    ring.setAttribute("stroke-dasharray", `${(norm * 108).toFixed(1)} 150`);
    if (fmt) vEl.textContent = fmt(cur);
    else if (meta.labels) {
      const idx = Math.max(0, Math.min(meta.labels.length - 1, Math.round(cur - min)));
      vEl.textContent = meta.labels[idx].slice(0, 10);
    } else vEl.textContent = meta.unit === "%" ? `${Math.round(cur * 100)}%` : cur.toFixed(2);
  };
  render(cur);
  addUpdater(knobUpdaters, key, render);
  wrap.addEventListener("pointerdown", (e) => {
    e.preventDefault(); wrap.setPointerCapture(e.pointerId);
    const startY = e.clientY, startV = cur;
    const mv = (ev) => { setParam(key, startV + (startY - ev.clientY) * (ev.shiftKey ? 0.0012 : 0.0055) * (max - min)); };
    const up = () => { wrap.removeEventListener("pointermove", mv); wrap.removeEventListener("pointerup", up); wrap.removeEventListener("pointercancel", up); };
    wrap.addEventListener("pointermove", mv); wrap.addEventListener("pointerup", up); wrap.addEventListener("pointercancel", up);
  });
  wrap.addEventListener("dblclick", () => setParam(key, def));
  const shown = (v) => { const was = cur; render(v); const t = vEl.textContent; render(was); return t; };
  typeableValue(vEl, label, min, max, shown, (v) => setParam(key, v));
  container.appendChild(wrap);
  return { wrap, render };
}

function bindSelect(domId, paramKey) {
  const el = document.getElementById(domId);
  if (!el) return;
  const meta = HB_PARAM_META[HB_PARAM_IDS[paramKey]];
  el.innerHTML = (meta.labels || []).map((t, i) => `<option value="${meta.min + i}">${t}</option>`).join("");
  el.value = state[paramKey];
  el.onchange = () => {
    setParam(paramKey, +el.value);
    if (paramKey === "mpe.profile") document.getElementById("lumi-badge").classList.toggle("hidden", +el.value !== 1);
  };
  addUpdater(selectUpdaters, paramKey, (v) => { el.value = Math.round(v); });
}

// ---- Hierarchical Preset & Scene Loading (with Category Locks!) ----
function loadSynthPreset(idx, push = true) {
  currentPresetIdx = idx;
  const p = HB_BANK.presets[idx];
  if (!p) return;
  const lockSynth = document.getElementById("lock-synth").checked;
  const lockFx    = document.getElementById("lock-fx").checked;
  for (const [k, v] of Object.entries(p.params)) {
    if (k.startsWith("drum.") || k.startsWith("auto.") || k.startsWith("riser.")) continue;
    if (lockSynth && (k.startsWith("osc") || k.startsWith("flt.") || k.startsWith("lfo1.") || k.startsWith("env") || k.startsWith("sub."))) continue;
    if (lockFx && (k.startsWith("fx.") || k.startsWith("dj."))) continue;
    setParam(k, v, push);
  }
  document.getElementById("preset-select").value = idx;
  document.getElementById("active-tags").innerHTML = p.tags.map(t => `<span class="tag-chip">${t}</span>`).join("");
}

function loadDjChain(idx, push = true) {
  const ch = DJ_FX_CHAINS[idx];
  if (!ch) return;
  for (const [k, v] of Object.entries(ch.params)) {
    setParam(k, v, push);
  }
  const sel = document.getElementById("dj-chain-select");
  if (sel) sel.value = String(idx);
  const autoBtn = document.getElementById("btn-dj-auto");
  if (autoBtn) autoBtn.classList.toggle("on", state["dj.auto"] > 0.5);
}

function loadScene(sceneIdx) {
  currentSceneIdx = sceneIdx;
  const sc = HB_BANK.scenes[sceneIdx];
  if (!sc) return;
  bpm = sc.bpm; document.getElementById("bpm-input").value = bpm;
  setParam("auto.vibe", sc.vibeIdx);
  if (!document.getElementById("lock-drums").checked) setParam("drum.genre", sc.drumGenre);
  loadSynthPreset(sc.slots.A, true);
  if (!document.getElementById("lock-fx").checked) {
    const matchIdx = DJ_FX_CHAINS.findIndex(ch => ch.vibeIdx === sc.vibeIdx);
    if (matchIdx >= 0) loadDjChain(matchIdx, true);
  }
  document.querySelectorAll(".slot-btn").forEach(b => b.classList.toggle("active", b.dataset.slot === "A"));
}

// ---- Automation Clip Player ----
function toggleClip() {
  const btn = document.getElementById("btn-clip-play");
  if (clipPlaying) { clearInterval(clipTimer); clipPlaying = false; btn.classList.remove("active"); btn.textContent = "▶ CLIP"; return; }
  const clip = HB_BANK.automationClips[+document.getElementById("auto-clip-select").value];
  if (!clip) return;
  clipPlaying = true; clipStep = 0; btn.classList.add("active"); btn.textContent = "■ STOP";
  clipTimer = setInterval(() => {
    for (const lane of clip.lanes) {
      const val = lane.steps[clipStep % lane.steps.length];
      setParam(lane.param, val);
    }
    clipStep++;
  }, (60 / bpm) * 1000);
}

function initUI() {
  if (IS_NATIVE) document.getElementById("btn-midi").classList.add("hidden");

  const scSel = document.getElementById("scene-select");
  scSel.innerHTML = HB_BANK.scenes.map((s, i) => `<option value="${i}">SCENE: ${s.name} (${s.bpm})</option>`).join("");
  scSel.value = currentSceneIdx;
  scSel.onchange = () => loadScene(+scSel.value);

  const pSel = document.getElementById("preset-select");
  pSel.innerHTML = HB_BANK.presets.map((p, i) => `<option value="${i}">[${p.pack}] ${p.name}</option>`).join("");
  pSel.onchange = () => { loadSynthPreset(+pSel.value, true); pushPatchUndo(); };
  document.getElementById("btn-prev-preset").onclick = () => { loadSynthPreset((currentPresetIdx - 1 + HB_BANK.presets.length) % HB_BANK.presets.length, true); pushPatchUndo(); };
  document.getElementById("btn-next-preset").onclick = () => { loadSynthPreset((currentPresetIdx + 1) % HB_BANK.presets.length, true); pushPatchUndo(); };

  // ---- A/B Patch Compare & Undo/Redo History ----
  const abSlots = [null, null];
  let abIdx = 0;
  const patchUndo = [];
  let patchUndoPos = -1;
  let restoringPatch = false;
  const abBtn = document.getElementById("btn-ab-toggle");
  const abCopyBtn = document.getElementById("btn-ab-copy");
  const undoBtn = document.getElementById("btn-undo");
  const redoBtn = document.getElementById("btn-redo");

  function snapshotPatch() { return { params: Object.assign({}, state), presetIdx: currentPresetIdx }; }
  function restorePatch(snap) {
    if (!snap || !snap.params) return;
    restoringPatch = true;
    try {
      for (const [k, v] of Object.entries(snap.params)) setParam(k, v, true);
      if (snap.presetIdx != null && HB_BANK.presets[snap.presetIdx]) {
        currentPresetIdx = snap.presetIdx;
        pSel.value = snap.presetIdx;
        document.getElementById("active-tags").innerHTML = HB_BANK.presets[snap.presetIdx].tags.map(t => `<span class="tag-chip">${t}</span>`).join("");
      }
    } finally {
      restoringPatch = false;
    }
  }
  function syncUndoBtns() {
    if (undoBtn) undoBtn.disabled = patchUndoPos <= 0;
    if (redoBtn) redoBtn.disabled = patchUndoPos < 0 || patchUndoPos >= patchUndo.length - 1;
  }
  let undoDebounce = 0;
  function pushPatchUndo(immediate = true) {
    if (restoringPatch) return;
    const commit = () => {
      const snap = snapshotPatch();
      const cur = patchUndo[patchUndoPos];
      if (cur && JSON.stringify(cur.params) === JSON.stringify(snap.params)) return;
      patchUndo.splice(patchUndoPos + 1);
      patchUndo.push(snap);
      if (patchUndo.length > 32) patchUndo.shift();
      patchUndoPos = patchUndo.length - 1;
      syncUndoBtns();
    };
    clearTimeout(undoDebounce);
    if (immediate) commit();
    else undoDebounce = setTimeout(commit, 250);
  }
  // Capture knob/select/scene gestures into undo history automatically
  document.addEventListener("pointerup", () => pushPatchUndo(false));
  document.addEventListener("change", (ev) => {
    if (ev.target && ev.target.tagName === "SELECT") pushPatchUndo(false);
  });
  if (abBtn) {
    abBtn.onclick = () => {
      abSlots[abIdx] = snapshotPatch();
      abIdx = 1 - abIdx;
      if (!abSlots[abIdx]) abSlots[abIdx] = snapshotPatch();
      else restorePatch(abSlots[abIdx]);
      abBtn.textContent = abIdx === 0 ? "A" : "B";
      abBtn.classList.toggle("active", abIdx === 1);
      if (abCopyBtn) abCopyBtn.textContent = abIdx === 0 ? "A→B" : "B→A";
    };
  }
  if (abCopyBtn) {
    abCopyBtn.onclick = () => {
      abSlots[1 - abIdx] = snapshotPatch();
    };
  }
  if (undoBtn) {
    undoBtn.onclick = () => {
      if (patchUndoPos > 0) { patchUndoPos--; restorePatch(patchUndo[patchUndoPos]); syncUndoBtns(); }
    };
  }
  if (redoBtn) {
    redoBtn.onclick = () => {
      if (patchUndoPos < patchUndo.length - 1) { patchUndoPos++; restorePatch(patchUndo[patchUndoPos]); syncUndoBtns(); }
    };
  }
  // Baseline captured cleanly on first user edit (or after initial preset load)
  if (!IS_NATIVE) setTimeout(() => pushPatchUndo(true), 120);

  document.querySelectorAll(".slot-btn").forEach(b => {
    b.onclick = () => {
      const sc = HB_BANK.scenes[currentSceneIdx];
      if (sc && sc.slots[b.dataset.slot] !== undefined) {
        loadSynthPreset(sc.slots[b.dataset.slot], true);
        document.querySelectorAll(".slot-btn").forEach(x => x.classList.toggle("active", x === b));
      }
    };
  });

  bindSelect("mpe-profile", "mpe.profile");
  bindSelect("osc1-wt", "osc1.wt");
  bindSelect("osc1-warp", "osc1.warp_mode");
  bindSelect("voice-mode", "voice.mode");
  bindSelect("flt-type", "flt.type");
  bindSelect("lfo-shape", "lfo1.shape");
  bindSelect("lfo-div", "lfo1.div");
  bindSelect("lfo-rseq", "lfo1.rate_seq");
  bindSelect("dist-mode", "fx.dist_mode");
  bindSelect("hc-stack", "fx.hc_stack");
  bindSelect("drum-genre", "drum.genre");
  bindSelect("dub-mode-select", "dub.mode");
  bindSelect("dub-mseg", "dub.mseg_shape");
  bindSelect("dub-flt2-type", "dub.flt2_type");
  bindSelect("dj-dub-style", "dj.dub_style");
  bindSelect("dj-dub-shape", "dj.dub_shape");
  bindSelect("dj-dub-target", "dj.dub_target");

  const c = id => document.getElementById(id);
  // View Tab Switcher (Push 3 Dubstep Mode vs Full Synth)
  const tabDub = c("tab-dubstep"), tabSyn = c("tab-synth");
  const viewDub = c("view-dubstep"), viewSyn = c("view-synth");
  function setStageTab(which) {
    const isDub = which === "dubstep";
    tabDub.classList.toggle("active", isDub); tabDub.setAttribute("aria-selected", String(isDub));
    tabSyn.classList.toggle("active", !isDub); tabSyn.setAttribute("aria-selected", String(!isDub));
    viewDub.classList.toggle("hidden", !isDub);
    viewSyn.classList.toggle("hidden", isDub);
  }
  tabDub.onclick = () => setStageTab("dubstep");
  tabSyn.onclick = () => setStageTab("synth");

  // Ableton Push 3 8-Encoder Hardware Deck Builder
  const p3BanksEl = c("push3-banks"), p3EncEl = c("push3-encoders");
  let activePushCleanups = [];
  function renderPush3Bank(bankIdx) {
    activePushBank = bankIdx;
    activePushCleanups.forEach(fn => fn());
    activePushCleanups = [];
    p3EncEl.innerHTML = "";
    const bank = PUSH3_BANKS[bankIdx] || PUSH3_BANKS[0];
    p3BanksEl.querySelectorAll(".push3-bank-btn").forEach((b, bi) => b.classList.toggle("active", bi === bankIdx));
    bank.slots.forEach(sl => {
      const slotEl = document.createElement("div");
      slotEl.className = "push3-slot";
      slotEl.innerHTML = `<span class="push3-slot-cc">${sl.cc}</span>`;
      const k = makeKnob(slotEl, sl.key, sl.lbl, sl.color, sl.fmt);
      activePushCleanups.push(() => { knobUpdaters.get(sl.key)?.delete(k.render); });
      p3EncEl.appendChild(slotEl);
    });
  }
  p3BanksEl.innerHTML = PUSH3_BANKS.map((b, i) => `<button class="push3-bank-btn${i === 0 ? " active" : ""}" data-bank="${i}">${b.name}</button>`).join("");
  p3BanksEl.querySelectorAll(".push3-bank-btn").forEach(btn => {
    btn.onclick = () => renderPush3Bank(Number(btn.dataset.bank));
  });
  renderPush3Bank(0);

  // Dubstep Engine Cards Knobs & Controls
  document.querySelectorAll(".feel-btn").forEach(b => {
    b.onclick = () => setParam("dub.feel_lock", Number(b.dataset.feel));
  });
  c("btn-midi-auto").onclick = () => setParam("dub.midi_auto", state["dub.midi_auto"] > 0.5 ? 0 : 1);
  c("push-cc-chk").onchange = e => setParam("dub.push_cc", e.target.checked ? 1 : 0);
  c("dj-dub-disp").oninput = e => { setParam("dj.k4_mode", 1); setParam("dj.dub_disp", +e.target.value); };
  c("dj-dub-ott").oninput  = e => { setParam("dj.k4_mode", 1); setParam("dj.dub_ott", +e.target.value); };
  c("dj-dub-metal").oninput = e => { setParam("dj.k4_mode", 1); setParam("dj.dub_metal", +e.target.value); };
  makeKnob(c("dub-wobble-knobs"), "macro.5", "Push Rate", "#39FF14", fmtFeelRate);
  makeKnob(c("dub-wobble-knobs"), "dub.lfo2_div", "LFO2 Div", "#00F0FF");
  makeKnob(c("dub-wobble-knobs"), "dub.lfo2_amt", "LFO2 Amt", "#D946EF");
  makeKnob(c("dub-flt2-knobs"), "dub.flt2_cutoff", "Flt2 Cut", "#D946EF", v => `${Math.round(v)}Hz`);
  makeKnob(c("dub-flt2-knobs"), "dub.flt2_res", "Flt2 Res", "#F43F5E");
  makeKnob(c("dub-flt2-knobs"), "dub.mb_dist", "MB Dist", "#F59E0B");
  makeKnob(c("dub-flt2-knobs"), "dub.yoi_crush", "Yoi Crush", "#00F0FF");
  makeKnob(c("dub-metal-knobs"), "dub.freq_shift", "Bode Hz", "#06B6D4", v => `${Math.round(v)}Hz`);
  makeKnob(c("dub-metal-knobs"), "dub.riddim_room", "Room", "#A855F7");
  makeKnob(c("dub-metal-knobs"), "dub.sub_drive", "Sub Warm", "#39FF14");
  makeKnob(c("dub-metal-knobs"), "fx.ott_depth", "OTT", "#F59E0B");

  makeKnob(c("osc1-knobs"), "osc1.pos", "WT Pos", "#D946EF");
  makeKnob(c("osc1-knobs"), "osc1.warp_amt", "Warp", "#F43F5E");
  makeKnob(c("osc1-knobs"), "osc1.detune", "Detune", "#00F0FF");
  makeKnob(c("flt-knobs"), "flt.cutoff", "Cutoff", "#39FF14", v => `${Math.round(v)}Hz`);
  makeKnob(c("flt-knobs"), "flt.res", "Res", "#F43F5E");
  makeKnob(c("flt-knobs"), "flt.drive", "Drive", "#F59E0B");
  makeKnob(c("osc2-knobs"), "osc2.ratio", "FM Ratio", "#00F0FF", v => `${v.toFixed(1)}x`);
  makeKnob(c("osc2-knobs"), "sub.level", "Sub Lvl", "#39FF14");
  makeKnob(c("osc2-knobs"), "noise.level", "Noise", "#F59E0B");
  makeKnob(c("osc2-knobs"), "env3.pitch_amt", "Gun Env", "#F43F5E", v => `${Math.round(v)}st`);
  makeKnob(c("lfo-knobs"), "lfo1.to_cut", "→ Cut", "#39FF14");
  makeKnob(c("lfo-knobs"), "lfo1.to_wt", "→ WT", "#D946EF");
  makeKnob(c("lfo-knobs"), "lfo1.to_amp", "→ Amp", "#00F0FF");
  makeKnob(c("fx-knobs"), "fx.dist_drive", "Dist", "#F43F5E");
  makeKnob(c("fx-knobs"), "fx.disp_amt", "Disperser", "#00F0FF");
  makeKnob(c("fx-knobs"), "fx.ott_depth", "OTT", "#39FF14");
  makeKnob(c("fx-knobs"), "fx.colour_wet", "Colour", "#D946EF");
  makeKnob(c("hc-knobs"), "fx.hc_mix", "HC Mix", "#00F0FF");
  makeKnob(c("hc-knobs"), "fx.hc_stretch", "Stretch", "#F43F5E", v => `${v.toFixed(1)}Hz`);
  makeKnob(c("hc-knobs"), "fx.hc_delay", "Delay", "#39FF14", v => `${v.toFixed(1)}ms`);
  makeKnob(c("hc-knobs"), "fx.hc_phase", "Phase", "#D946EF");
  makeKnob(c("hc-knobs"), "fx.hc_width", "Width", "#F59E0B", v => `x${Math.round(v)}`);
  makeKnob(c("hc-knobs"), "fx.hc_fb", "Feedback", "#06B6D4");
  makeKnob(c("hc-knobs"), "fx.hc_rate", "Rate", "#A855F7", v => `${v.toFixed(2)}Hz`);
  makeKnob(c("hc-knobs"), "fx.hc_lfo_amt", "LFO Amt", "#22D3EE");

  const djChainSel = c("dj-chain-select");
  if (djChainSel) {
    djChainSel.innerHTML = DJ_FX_CHAINS.map((ch, i) => `<option value="${i}">${ch.name}</option>`).join("");
    djChainSel.onchange = () => loadDjChain(+djChainSel.value, true);
  }

  makeKnob(c("dj-knobs"), "dj.pitch", "Key", "#F59E0B", v => `${Math.round(v)}st`);
  makeKnob(c("dj-knobs"), "dj.drive", "Drive", "#F43F5E");
  makeKnob(c("dj-knobs"), "dj.filter", "Filter", "#00F0FF");
  makeKnob(c("dj-knobs"), "dj.k4_amt", "Dubstep", "#39FF14");
  makeKnob(c("dj-knobs"), "dj.echo", "Echo", "#D946EF");
  makeKnob(c("dj-knobs"), "dj.wash", "Wash", "#06B6D4");

  c("sub-lock").onchange = e => setParam("mpe.sub_lock", e.target.checked ? 1 : 0);
  c("sub-direct").onchange = e => setParam("sub.direct", e.target.checked ? 1 : 0);
  c("drum-lvl").oninput = e => setParam("drum.level", +e.target.value);
  c("sc-duck").oninput = e => setParam("drum.sc_duck", +e.target.value);
  c("bpm-input").onchange = e => { bpm = Math.max(70, Math.min(190, +e.target.value || 140)); if (!IS_NATIVE && state["drum.play"] > 0.5) startBrowserDrums(); };
  c("btn-toggle-dj").onclick = e => { e.target.classList.toggle("active"); c("dj-strip").classList.toggle("hidden"); };
  c("btn-dj-auto").onclick = e => { const on = state["dj.auto"] < 0.5 ? 1 : 0; setParam("dj.auto", on); e.target.classList.toggle("on", !!on); };
  c("btn-magic").onclick = e => {
    const on = !(state["auto.on"] > 0.5 && state["drum.play"] > 0.5 && state["dj.auto"] > 0.5);
    setParam("auto.on", on ? 1 : 0);
    setParam("drum.play", on ? 1 : 0);
    setParam("dj.auto", on ? 1 : 0);
    e.target.textContent = on ? "✨ Magic Button (Automix: ON)" : "✨ Magic Button (Automix)";
    c("btn-auto-cond").classList.toggle("active", on);
    c("btn-dj-auto").classList.toggle("on", on);
    c("btn-drum-play").classList.toggle("on", on);
    c("btn-drum-play").textContent = on ? "■ STOP DRUMS" : "▶ LOOP DRUMS";
    if (on && !clipPlaying) toggleClip();
    else if (!on && clipPlaying) toggleClip();
    if (!IS_NATIVE) { if (on) startBrowserDrums(); else clearInterval(drumTimer); }
  };
  c("btn-auto-cond").onclick = e => {
    const on = state["auto.on"] < 0.5 ? 1 : 0; setParam("auto.on", on); e.target.classList.toggle("active", !!on);
    if (!IS_NATIVE) { if (on) startBrowserDrums(); else clearInterval(drumTimer); }
  };
  c("btn-panic").onclick = () => { postNative({ type: "panic" }); for (const k of [...voiceMPE.keys()]) noteOff(k); };
  c("btn-drum-play").onclick = e => {
    const on = state["drum.play"] < 0.5 ? 1 : 0; setParam("drum.play", on);
    e.target.classList.toggle("on", !!on); e.target.textContent = on ? "■ STOP DRUMS" : "▶ LOOP DRUMS";
    if (!IS_NATIVE) { if (on) startBrowserDrums(); else clearInterval(drumTimer); }
  };
  c("btn-riser").onclick = e => {
    const on = state["riser.trig"] < 0.5 ? 1 : 0; setParam("riser.trig", on); e.target.classList.toggle("on", !!on);
    if (!IS_NATIVE && on && state["drum.play"] < 0.5) { setParam("drum.play", 1); c("btn-drum-play").classList.add("on"); startBrowserDrums(); }
  };

  c("auto-clip-select").innerHTML = HB_BANK.automationClips.map((cl, i) => `<option value="${i}">[${cl.family}] ${cl.name}</option>`).join("");
  c("btn-clip-play").onclick = toggleClip;

  // Playable 5D MPE Surface
  const notes = ["C","C#","D","D#","E","F","F#","G","G#","A","A#","B","C+"];
  const kb = c("mpe-keyboard");
  notes.forEach((n, idx) => {
    const key = document.createElement("div");
    key.className = "mpe-key" + (n.includes("#") ? " black" : "");
    key.textContent = n;
    const midi = 36 + idx;
    key.addEventListener("pointerdown", (e) => {
      e.preventDefault(); key.setPointerCapture(e.pointerId); key.classList.add("active");
      const r = key.getBoundingClientRect();
      const slide = Math.max(0, Math.min(1, 1 - (e.clientY - r.top) / r.height));
      noteOn(`ptr-${idx}`, midi, 0.92, slide, 0.35, 1 + (idx % 14));
      const startX = e.clientX;
      const mv = (ev) => {
        const sl = Math.max(0, Math.min(1, 1 - (ev.clientY - r.top) / r.height));
        const gl = ((ev.clientX - startX) / 40) * 2;
        const pr = Math.max(0, Math.min(1, ev.pressure > 0 && ev.pressure !== 0.5 ? ev.pressure : sl));
        updateVoiceMPE(`ptr-${idx}`, { glide: gl, slide: sl, press: pr });
      };
      const up = () => {
        key.classList.remove("active"); noteOff(`ptr-${idx}`);
        key.removeEventListener("pointermove", mv); key.removeEventListener("pointerup", up);
      };
      key.addEventListener("pointermove", mv); key.addEventListener("pointerup", up);
    });
    kb.appendChild(key);
  });

  // Computer Keyboard A-K + W/E/T/Y/U (with Z/X octave shift) for instant jamming
  const KB_MAP = { a:0, w:1, s:2, e:3, d:4, f:5, t:6, g:7, y:8, h:9, u:10, j:11, k:12 };
  let kbOct = 36;
  window.addEventListener("keydown", (e) => {
    if (e.repeat || e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
    const ch = e.key.toLowerCase();
    if (ch === "z") { kbOct = Math.max(24, kbOct - 12); return; }
    if (ch === "x") { kbOct = Math.min(60, kbOct + 12); return; }
    if (KB_MAP[ch] !== undefined) {
      const idx = KB_MAP[ch];
      kb.children[idx]?.classList.add("active");
      noteOn(`kb-${ch}`, kbOct + idx, 0.92, 0.55, 0.35, 1 + (idx % 14));
    }
  });
  window.addEventListener("keyup", (e) => {
    const ch = e.key.toLowerCase();
    if (KB_MAP[ch] !== undefined) {
      kb.children[KB_MAP[ch]]?.classList.remove("active");
      noteOff(`kb-${ch}`);
    }
  });

  // In-App Original MPE MIDI Study Player
  const midiSel = c("midi-study-select");
  midiSel.innerHTML = BUNDLED_MIDIS.map((m, i) => `<option value="${i}">${m.label}</option>`).join("");
  const btnMidiPlay = c("btn-midi-play");
  const midiPlayer = new MidiStudyPlayer({
    onBpm: (b) => { bpm = Math.max(70, Math.min(190, Math.round(b))); c("bpm-input").value = bpm; },
    onNoteOn: (ch, note, vel) => noteOn(`mp-${ch}-${note}`, note, vel, 0.5, 0.2, ch || 1),
    onNoteOff: (ch, note) => noteOff(`mp-${ch}-${note}`),
    onPB: (ch, norm) => { for (const [k, vm] of voiceMPE) if (vm.ch === ch) updateVoiceMPE(k, { glide: norm * 48 }); },
    onSlide: (ch, val) => { for (const [k, vm] of voiceMPE) if (vm.ch === ch) updateVoiceMPE(k, { slide: val }); },
    onPress: (ch, val) => { for (const [k, vm] of voiceMPE) if (vm.ch === ch) updateVoiceMPE(k, { press: val }); },
    onStop: () => { btnMidiPlay.classList.remove("active"); btnMidiPlay.textContent = "▶ PLAY MIDI"; for (const k of [...voiceMPE.keys()]) if (String(k).startsWith("mp-")) noteOff(k); }
  });
  btnMidiPlay.onclick = async () => {
    if (midiPlayer.playing) { midiPlayer.stop(); return; }
    btnMidiPlay.classList.add("active"); btnMidiPlay.textContent = "■ STOP MIDI";
    try { await midiPlayer.playUrl(BUNDLED_MIDIS[+midiSel.value].path); } catch { midiPlayer.stop(); }
  };
  window.addEventListener("dragover", e => e.preventDefault());
  window.addEventListener("drop", async e => {
    e.preventDefault(); const f = e.dataTransfer?.files?.[0];
    if (f && f.name.toLowerCase().endsWith(".mid")) { btnMidiPlay.classList.add("active"); btnMidiPlay.textContent = `■ ${f.name}`; midiPlayer.playParsed(parseMidiBinary(await f.arrayBuffer())); }
  });

  // Web MIDI MPE Listener (browser only; in native DAW plugin, MIDI arrives directly from host)
  c("btn-midi").onclick = async () => {
    if (!navigator.requestMIDIAccess) {
      const btn = c("btn-midi");
      btn.textContent = (window.webkit && window.webkit.messageHandlers) ? "DAW MIDI" : "NO WEB MIDI";
      btn.title = (window.webkit && window.webkit.messageHandlers)
        ? "Receiving MIDI directly from your DAW host"
        : "Use Chrome, Edge, or Brave for Web MIDI MPE in standalone browser mode";
      return;
    }
    const access = await navigator.requestMIDIAccess();
    for (const inp of access.inputs.values()) {
      inp.onmidimessage = ({ data }) => {
        const st = data[0] & 0xF0, ch = data[0] & 0x0F;
        if (st === 0x90 && data[2] > 0) noteOn(`m-${ch}-${data[1]}`, data[1], data[2] / 127, 0.5, 0, ch);
        else if (st === 0x80 || (st === 0x90 && data[2] === 0)) noteOff(`m-${ch}-${data[1]}`);
        else if (st === 0xE0) { const gl = (((data[2] << 7) | data[1]) - 8192) / 8192 * 48; for (const [k, vm] of voiceMPE) if (vm.ch === ch) updateVoiceMPE(k, { glide: gl }); }
        else if (st === 0xB0 && data[1] === 74) { for (const [k, vm] of voiceMPE) if (vm.ch === ch) updateVoiceMPE(k, { slide: data[2] / 127 }); }
        else if (st === 0xD0) { for (const [k, vm] of voiceMPE) if (vm.ch === ch) updateVoiceMPE(k, { press: data[1] / 127 }); }
      };
    }
    c("btn-midi").classList.add("active"); c("btn-midi").textContent = "MIDI ON";
  };

  // Native mode: pull saved DAW state instead of overwriting with default preset!
  if (IS_NATIVE) postNative({ type: "getState" });
  else loadScene(currentSceneIdx);
  requestAnimationFrame(drawViz);
}

function evalMsegCurve(mseg, ph) {
  ph = ph - Math.floor(ph);
  if (mseg === 1) {
    if (ph < 0.16) return 0.5 - 0.5 * Math.cos(Math.PI * (ph / 0.16));
    if (ph < 0.52) { const t = (ph - 0.16) / 0.36; return 0.82 - 0.28 * Math.sin(Math.PI * t) + 0.18 * (1 - t); }
    const t = (ph - 0.52) / 0.48; return 0.82 * (1 - t) * (1 - t);
  }
  if (mseg === 2) return ph < 0.03 ? ph / 0.03 : Math.exp(-5.8 * (ph - 0.03));
  if (mseg === 3) {
    if (ph < 0.025) return ph / 0.025;
    if (ph < 0.42) return Math.exp(-8.5 * (ph - 0.025));
    if (ph < 0.46) return (ph - 0.42) / 0.04;
    if (ph < 0.86) return Math.exp(-7.5 * (ph - 0.46));
    return 0;
  }
  if (mseg === 4) return ph < 0.82 ? Math.pow(ph / 0.82, 2.2) : 1 - (ph - 0.82) / 0.18;
  if (mseg === 5) return ph < 0.48 ? 0.82 * (0.5 - 0.5 * Math.cos(Math.PI * 2 * (ph / 0.48))) : 0.5 - 0.5 * Math.cos(Math.PI * 2 * ((ph - 0.48) / 0.52));
  if (mseg === 6) { const s = (ph * 3) % 1; return s < 0.08 ? s / 0.08 : Math.exp(-5.2 * (s - 0.08)); }
  if (mseg === 7) {
    if (ph < 0.12) return ph / 0.12;
    if (ph < 0.38) return 1 - 0.45 * ((ph - 0.12) / 0.26);
    if (ph < 0.65) return 0.55 + 0.40 * Math.sin(Math.PI * ((ph - 0.38) / 0.27));
    const t = (ph - 0.65) / 0.35; return 0.55 * (1 - t) * (1 - t);
  }
  if (mseg === 8) { const lv = [1.0, 0.42, 0.88, 0.22]; return lv[Math.floor(ph * 4) & 3]; }
  if (mseg === 9) return ph < 0.05 ? ph / 0.05 : (ph < 0.55 ? 1 : 0.5 + 0.5 * Math.cos(Math.PI * ((ph - 0.55) / 0.45)));
  return 0.5 - 0.5 * Math.cos(Math.PI * 2 * ph);
}

let animT = 0;
function drawViz() {
  animT += 0.025;
  // 1. Dubstep MSEG Wobble Curve + Live Native Audio Scope
  const mc = document.getElementById("dub-mseg-canvas");
  if (mc) {
    const mg = mc.getContext("2d"), mw = mc.width, mh = mc.height;
    mg.fillStyle = "#06080d"; mg.fillRect(0, 0, mw, mh);
    mg.strokeStyle = "rgba(255,255,255,0.06)"; mg.lineWidth = 1;
    for (let i = 1; i < 4; i++) { const gx = (mw * i) / 4; mg.beginPath(); mg.moveTo(gx, 0); mg.lineTo(gx, mh); mg.stroke(); }
    // Live audio scope in background
    if (liveNativeScope && liveNativeScope.length) {
      mg.beginPath(); mg.strokeStyle = "rgba(0,240,255,0.35)"; mg.lineWidth = 1.4;
      for (let i = 0; i < liveNativeScope.length; i++) {
        const x = (i / (liveNativeScope.length - 1)) * mw;
        const y = mh * 0.5 - liveNativeScope[i] * (mh * 0.42);
        if (i === 0) mg.moveTo(x, y); else mg.lineTo(x, y);
      }
      mg.stroke();
    }
    const mseg = Math.round(state["dub.mseg_shape"] || 0);
    mg.beginPath();
    const grad = mg.createLinearGradient(0, 0, mw, 0);
    grad.addColorStop(0, "#00f0ff"); grad.addColorStop(0.5, "#d946ef"); grad.addColorStop(1, "#39ff14");
    mg.strokeStyle = grad; mg.lineWidth = 2.2;
    for (let x = 0; x <= mw; x += 3) {
      const y = mh - 8 - evalMsegCurve(mseg, x / mw) * (mh - 16);
      if (x === 0) mg.moveTo(x, y); else mg.lineTo(x, y);
    }
    mg.stroke();
    const px = ((animT * 0.6) % 1) * mw;
    const py = mh - 8 - evalMsegCurve(mseg, (animT * 0.6) % 1) * (mh - 16);
    mg.fillStyle = "#fff"; mg.beginPath(); mg.arc(px, py, 3.5, 0, Math.PI * 2); mg.fill();
  }
  // 2. Full Synth 3D Wavetable + Spectrum
  const c = document.getElementById("viz-canvas"), g = c.getContext("2d"), w = c.width, h = c.height;
  g.fillStyle = "#06080d"; g.fillRect(0, 0, w, h);
  for (let s = 0; s < 10; s++) {
    const depth = s / 9, yBase = 36 + depth * 108;
    g.beginPath();
    g.strokeStyle = `hsla(${190 + depth * 115}, 95%, ${45 + depth * 25}%, ${0.22 + depth * 0.72})`;
    g.lineWidth = s === 9 ? 2.2 : 1.1;
    for (let x = 0; x <= w; x += 6) {
      const ph = (x / w) * Math.PI * 4, morph = state["osc1.pos"] + depth * 0.4 + Math.sin(animT) * 0.12;
      const warp = 1 + (state["osc1.warp_amt"] || 0.4) * 3.5;
      const y = yBase - Math.sin(ph + Math.sin(ph * warp) * morph) * (22 * (0.4 + 0.6 * depth));
      if (x === 0) g.moveTo(x, y); else g.lineTo(x, y);
    }
    g.stroke();
  }
  if (analyser) {
    const bins = new Uint8Array(analyser.frequencyBinCount); analyser.getByteFrequencyData(bins);
    g.fillStyle = "rgba(0, 240, 255, 0.22)";
    const bw = w / bins.length;
    for (let i = 0; i < bins.length; i++) { const bh = (bins[i] / 255) * (h * 0.55); g.fillRect(i * bw, h - bh, bw - 1, bh); }
  }
  document.getElementById("bar-strike").style.width = `${Math.round(liveMPE.strike * 100)}%`;
  document.getElementById("bar-glide").style.width  = `${Math.round(Math.max(0, Math.min(1, liveMPE.glide)) * 100)}%`;
  document.getElementById("bar-slide").style.width  = `${Math.round(liveMPE.slide * 100)}%`;
  document.getElementById("bar-press").style.width  = `${Math.round(liveMPE.press * 100)}%`;
  requestAnimationFrame(drawViz);
}

initUI();
