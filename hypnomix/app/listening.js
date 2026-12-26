// The Listening Zone: hear every song you mixed, mastered or remixed, rate it, write a note at a second, and send a fix.
// Its data is /api/remix/ (listening_api.py), the same notes, stars and orders a paired phone has.
//
//   Listening.mount(el, {mode: 'browser' | 'radio', compact, advanced})   draw the zone into el (again: it moves or changes, the music goes on)
//                                                                (over: the window it stands in, for the box and the messages)
//   Listening.choose(slug, letter, version)                      show a version, ready to play
//   Listening.unmount()                                          take the zone away; the music and the bar stay
//   Listening.mountBar(el)                                       the player bar that stays on every page
//   Listening.now()                                              null, or {slug, letter, version, song, remix, t, duration, rating, playing, gain}
//   Listening.playing()   Listening.play(slug, letter, version, t)   Listening.pause()   Listening.refresh()
//   Listening.openSendJob({kind: 'fix' | 'next', note, t})       the order box; the music goes on
//   Listening.addSong()                                          pick files on this computer and add them
//   Listening.orders()   Listening.playOrder(id)   Listening.hideOrder(id)   the orders the zone shows, for the chat's own strip
//
// Events on document: 'listening:now' (detail: now()) and 'listening:jobs' (detail: {jobs}).
(() => {
'use strict';
if (window.Listening) return;

const API = '/api/remix/', FADE = 0.45, CUT = 0.12, KEEP = 'hx.listening', MAX_SPOKEN = 180;
const FILTERS = [['all', 'All'], ['best', '4–5★'], ['waiting', 'Waiting for your OK'], ['unrated', 'Unrated'], ['notes', 'Has notes']];
const LOOPS = ['off', 'all', 'one'], LOOP_WORD = {off: 'Loop is off', all: 'Loop all songs', one: 'Loop this song'};
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const token = () => (typeof TOKEN === 'string' ? TOKEN : window.HX_TOKEN || '');
const reduced = () => !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
const clock = t => { t = Math.max(0, Math.floor(+t || 0)); const h = Math.floor(t / 3600), m = Math.floor(t / 60) % 60, s = String(t % 60).padStart(2, '0'); return h ? h + ':' + String(m).padStart(2, '0') + ':' + s : m + ':' + s; };
const place = c => c.slug + '/' + c.letter + '/' + c.version;
const same = (a, b) => !!a && !!b && a.slug === b.slug && a.letter === b.letter && a.version === b.version;
const isOpen = j => j.status === 'pending' || j.status === 'claimed';
const wait = ms => new Promise(r => setTimeout(r, ms));
const store = {
  get() { try { const v = JSON.parse(localStorage.getItem(KEEP) || '{}'); return v && typeof v === 'object' ? v : {}; } catch (e) { return {}; } },
  set(v) { try { localStorage.setItem(KEEP, JSON.stringify(Object.assign(store.get(), v))); } catch (e) { /* a private window: nothing is remembered */ } },
};
// A song with one take is often called like the song itself: then its name is said once.
const takeName = (s, r) => (r.name === s.title && s.remixes.length === 1 ? '' : r.name);
const sub = (s, r, version) => [takeName(s, r), 'v' + version].filter(Boolean).join(' · ');
const day = s => {
  const d = s ? new Date(/^\d{4}-\d\d-\d\d$/.test(s) ? s + 'T12:00:00' : s) : null;
  if (!d || isNaN(d)) return '';
  const o = {month: 'short', day: 'numeric'};
  if (d.getFullYear() !== new Date().getFullYear()) o.year = 'numeric';
  return d.toLocaleDateString(undefined, o);
};

const svg = (d, more) => `<svg viewBox="0 0 24 24" width="1.25em" height="1.25em" aria-hidden="true" focusable="false" fill="currentColor"${more || ''}>${d}</svg>`;
const line = d => svg(d, ' style="fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round"');
const I = {
  play: svg('<path d="M8 5.2v13.6a.8.8 0 0 0 1.22.68l10.9-6.8a.8.8 0 0 0 0-1.36L9.22 4.52A.8.8 0 0 0 8 5.2z"/>'),
  pause: svg('<rect x="6" y="5" width="4.2" height="14" rx="1"/><rect x="13.8" y="5" width="4.2" height="14" rx="1"/>'),
  next: svg('<path d="M5 6v12a.8.8 0 0 0 1.24.67L15 12.8V18h3V6h-3v5.2L6.24 5.33A.8.8 0 0 0 5 6z"/>'),
  prev: svg('<path d="M19 6v12a.8.8 0 0 1-1.24.67L9 12.8V18H6V6h3v5.2l8.76-5.87A.8.8 0 0 1 19 6z"/>'),
  star: svg('<path d="M12 2.8l2.8 5.9 6.4.8-4.7 4.4 1.2 6.4L12 17.2l-5.7 3.1 1.2-6.4L2.8 9.5l6.4-.8z"/>'),
  loud: line('<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z" style="fill:currentColor"/><path d="M15.5 9a4.2 4.2 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11"/>'),
  mute: line('<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z" style="fill:currentColor"/><path d="M16 9.5l5 5M21 9.5l-5 5"/>'),
  shuffle: line('<path d="M3 7h3.5c5 0 6 10 11 10H21M3 17h3.5c1.6 0 2.8-1 3.8-2.4M13.7 9.4C14.7 8 15.9 7 17.5 7H21M18.5 4.5L21 7l-2.5 2.5M18.5 14.5L21 17l-2.5 2.5"/>'),
  loop: line('<path d="M4 11V9.5A3.5 3.5 0 0 1 7.5 6H20M17 3l3 3-3 3M20 13v1.5a3.5 3.5 0 0 1-3.5 3.5H4M7 21l-3-3 3-3"/>'),
  send: line('<path d="M21 3L10.5 13.5M21 3l-6.5 18-4-7.5L3 9.5z"/>'),
  mic: line('<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3"/>'),
  folder: line('<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2.5h8.5A1.5 1.5 0 0 1 21 9v8.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/>'),
  open: line('<path d="M9 6l6 6-6 6"/>'),
  x: line('<path d="M6 6l12 12M18 6L6 18"/>'),
  note: line('<path d="M4 5h16v11H10l-4.5 4v-4H4z"/>'),
};

// ---------------------------------------------------------------- what is known
const kept = store.get();
const Z = {
  songs: [], folder: null, agent: null, canChoose: false, jobs: [], loaded: false, trouble: '', raw: '', rawJobs: '',
  mode: kept.mode === 'radio' ? 'radio' : 'browser', compact: false, advanced: false, q: '', filter: FILTERS.some(f => f[0] === kept.filter) ? kept.filter : 'all',
  open: {}, takes: {}, cur: null, at: 0, dur: 0, playing: false, busy: false, seen: false,
  shuffle: kept.shuffle === true, loop: LOOPS.includes(kept.loop) ? kept.loop : 'off', volume: typeof kept.volume === 'number' && kept.volume >= 0 && kept.volume <= 1 ? kept.volume : 0.9, muted: false,
  order: [], back: [], cmp: null, notes: {}, draft: '', draftAt: null, timed: true, more: false, asking: '', spoken: null, folderBox: false,
  even: kept.even !== false, loud: {}, compared: '',
  box: null, hidden: Array.isArray(kept.hidden) ? kept.hidden : [], el: null, bar: null, drag: null,
};
const songOf = slug => Z.songs.find(s => s.slug === slug);
const takeOf = (slug, letter) => { const s = songOf(slug); return s && s.remixes.find(r => r.letter === letter); };
const versionOf = c => { const r = c && takeOf(c.slug, c.letter); return r && r.versions.find(v => v.version === c.version); };
const hear = r => r.versions.filter(v => !v.removed);
const firstOf = r => r.versions.find(v => v.version === r.default && !v.removed) || hear(r)[0];

async function ask(method, route, body, headers) {
  const o = {method, headers: Object.assign({}, headers)};
  if (method !== 'GET') o.headers['X-Hypnomix'] = token();
  if (body !== undefined) { o.body = body instanceof Blob ? body : JSON.stringify(body); if (!(body instanceof Blob)) o.headers['Content-Type'] = 'application/json'; }
  let r;
  try { r = await fetch(API + route, o); } catch (e) { throw new Error('HypnoMix does not answer. Is it still open?'); }
  const j = await r.json().catch(() => null);
  if (!r.ok) { const e = new Error((j && j.error) || 'That did not work (' + r.status + ').'); e.status = r.status; throw e; }
  return j || {};
}

const newest = s => Math.max(0, ...s.remixes.map(r => Math.max(0, ...r.versions.map(v => Date.parse(v.created) || 0))));
function take(o) {
  const raw = JSON.stringify(o);
  if (raw === Z.raw && Z.loaded) return false;
  Object.assign(Z, {raw, songs: (o.songs || []).map(s => [newest(s), s]).sort((a, b) => b[0] - a[0]).map(x => x[1]), folder: o.folder || null, agent: o.agent || null, canChoose: !!o.canChoose, loaded: true, trouble: ''});
  if (!Z.cur && kept.cur && versionOf(kept.cur)) {                   // where the person was, before a reload
    Z.cur = {slug: kept.cur.slug, letter: kept.cur.letter, version: kept.cur.version}; Z.at = +kept.at || 0;
    prepare();
  }
  if (Z.cur && !versionOf(Z.cur)) {                                 // another folder is shown now, or the file is gone
    seq++; drop(coming); drop(deck); coming = deck = null; Object.assign(Z, {cur: null, cmp: null, playing: false, busy: false, at: 0, dur: 0});
  }
  arrange();
  return true;
}
function takeJobs(list) {
  const raw = JSON.stringify(list);
  if (raw === Z.rawJobs) return false;
  Z.rawJobs = raw; Z.jobs = list; tellJobs();
  return true;
}
const tellJobs = () => document.dispatchEvent(new CustomEvent('listening:jobs', {detail: {jobs: Z.jobs}}));
let asking = null, timer = null;
function refresh() {
  if (asking) return asking;
  asking = (async () => {
    try {
      const [o, j] = await Promise.all([ask('GET', 'overview'), ask('GET', 'jobs')]);
      const a = take(o), b = takeJobs(j.jobs || []);
      if (a || b || !Z.seen) { Z.seen = true; if (Z.cur) measure(Z.cur); draw(); emit(true); }
      const v = versionOf(Z.cur), had = v && Z.notes[place(Z.cur)];
      if (v && (!had || had.length !== v.commentCount)) loadNotes(true);           // a note written elsewhere: on a phone, in another window
    } catch (e) {
      Z.trouble = e.message; draw();
    } finally { asking = null; plan(); }
  })();
  return asking;
}
// While an order is open it is asked for every 3 seconds; else, now and then, whether something changed elsewhere (a phone, a new file).
function plan() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    if (document.hidden) return plan();
    if (!Z.jobs.some(isOpen)) return refresh();
    try {
      const was = Z.jobs.map(j => j.id + j.status + (j.resultVersion || '')).join();
      if (takeJobs((await ask('GET', 'jobs')).jobs || [])) {
        draw();
        if (was !== Z.jobs.map(j => j.id + j.status + (j.resultVersion || '')).join()) return refresh();
      }
    } catch (e) { /* the next round asks again */ }
    plan();
  }, Z.jobs.some(isOpen) ? 3000 : Z.el || Z.bar ? 20000 : 60000);
}
document.addEventListener('visibilitychange', () => { if (!document.hidden && Z.loaded) refresh(); meter(); });

async function loadNotes(force) {
  const c = Z.cur; if (!c) return;
  const p = place(c);
  if (Z.notes[p] && !force) return;
  try { Z.notes[p] = (await ask('GET', 'comments/' + p)).comments || []; } catch (e) { return; }
  draw();
}

// ---------------------------------------------------------------- which songs, in which order
function fits(v, r) {
  if (v.removed) return false;
  if (Z.filter === 'best') return v.rating >= 4;
  if (Z.filter === 'waiting') return v.pending && !v.declined;
  if (Z.filter === 'unrated') return !v.rating;
  if (Z.filter === 'notes') return v.commentCount > 0;
  return true;
}
const found = (s, r) => { const q = Z.q.trim().toLowerCase(); return !q || (s.title + ' ' + (r ? r.name : s.remixes.map(x => x.name).join(' '))).toLowerCase().includes(q); };
const takesShown = s => s.remixes.filter(r => (found(s) && (s.title.toLowerCase().includes(Z.q.trim().toLowerCase()) || found(s, r))) && r.versions.some(v => fits(v, r)));
const songsShown = () => Z.songs.map(s => ({s, takes: takesShown(s)})).filter(x => x.takes.length);
// One entry a take: what plays first, or with a filter the newest version that fits it.
function list() {
  const out = [];
  for (const {s, takes} of songsShown()) for (const r of takes) {
    const first = firstOf(r), v = first && fits(first, r) ? first : r.versions.find(x => fits(x, r));
    if (v) out.push({slug: s.slug, letter: r.letter, version: v.version});
  }
  return out;
}
const key = c => c.slug + '/' + c.letter;
function arrange(again) {
  const all = list(), by = new Map(all.map(c => [key(c), c]));
  if (!Z.shuffle) { Z.order = all; return; }
  const stay = again ? [] : Z.order.filter(c => by.has(key(c))).map(c => by.get(key(c)));
  const had = new Set(stay.map(key)), fresh = all.filter(c => !had.has(key(c)));
  for (let i = fresh.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [fresh[i], fresh[j]] = [fresh[j], fresh[i]]; }
  Z.order = stay.concat(fresh);
  const at = again && Z.cur ? Z.order.findIndex(c => key(c) === key(Z.cur)) : -1;
  if (at > 0) Z.order.unshift(Z.order.splice(at, 1)[0]);
}
function after(step) {
  const n = Z.order.length; if (!n) return null;
  const at = Z.cur ? Z.order.findIndex(c => key(c) === key(Z.cur)) : -1;
  if (at < 0) return Z.order[step > 0 ? 0 : n - 1];
  const to = at + step;
  return to >= 0 && to < n ? Z.order[to] : Z.loop === 'all' ? Z.order[(to + n) % n] : null;
}
function next() {
  const c = after(1);
  if (c) return go(c);
  say('That was the last song.');
}
function prev() {
  if (Z.at > 4 || !Z.cur) return seek(0);
  const back = Z.back.pop();
  if (back && versionOf(back)) return go(back, 0, true);
  const c = after(-1); return c ? go(c, 0, true) : seek(0);
}
const go = (c, t, silent) => start(c, t == null ? 0 : t, silent);

// ---------------------------------------------------------------- the player: its sounds are not part of the page's drawing
let ctx = null, master = null, taps = null, deck = null, coming = null, seq = 0, ducked = 1;
// WebKit (the app's own window on a Mac, Safari) takes about 0.3 s from a jump to the sound. And through Web Audio it goes on with the old place for up to
// 1.5 s after a jump and stays a second behind after a pause (measured on the samples): there each song plays without it, so without the level meter,
// and versions are matched in loudness by turning the louder one down only.
const LATE = /AppleWebKit/.test(navigator.userAgent) && !/Chrom|Edg|Android/.test(navigator.userAgent), START = 0.29;
let lead = LATE ? START + 0.06 : 0;                                   // how far ahead to jump, so that both versions are at the same second; the last jump tells
sound.no = LATE;
function sound() {
  if (ctx || sound.no) return;
  const A = window.AudioContext || window.webkitAudioContext;
  if (!A) { sound.no = true; return; }
  try {
    ctx = new A(); master = ctx.createGain(); master.channelCount = 2; master.channelCountMode = 'explicit';       // a mono song is in both meters
    const split = ctx.createChannelSplitter(2);
    taps = [0, 1].map(n => { const a = ctx.createAnalyser(); a.fftSize = 1024; split.connect(a, n); return a; });
    master.gain.value = Z.muted ? 0 : Math.pow(Z.volume, 2); master.connect(ctx.destination); master.connect(split);
  } catch (e) { sound.no = true; ctx = null; }
}
function volume() {
  const v = Z.muted ? 0 : Math.pow(Z.volume, 2) * ducked;
  if (master) master.gain.setTargetAtTime(v, ctx.currentTime, 0.03);
  else for (const d of [deck, coming]) if (d) d.audio.volume = v * d.level * d.even;
}
function duck(on) { ducked = on ? 0.2 : 1; volume(); }
const urlOf = (c, wav) => { const v = versionOf(c); return v ? API + 'audio/' + c.slug + '/' + encodeURIComponent(v.file) + (wav ? '?wav=1' : '') : ''; };
function makeDeck(c) {
  const audio = new Audio(), d = {audio, c, level: 1, even: times10(evenBy(c)), gain: null, trim: null, wav: false, dead: false};
  audio.preload = 'auto';
  const aiff = /\.aiff?$/i.test((versionOf(c) || {}).file || '');
  d.wav = aiff && !audio.canPlayType('audio/aiff');
  audio.src = urlOf(c, d.wav);
  const on = (n, f) => audio.addEventListener(n, () => { if (!d.dead && (d === deck || (!deck && d === coming))) f(); });
  on('timeupdate', tick); on('durationchange', () => { Z.dur = finite(audio.duration); emit(true); times(); });
  on('ended', ended);
  on('pause', () => { if (audio.paused && !audio.ended && !coming && Z.playing) { Z.playing = false; changed(); } });       // the system stopped it: headphones out, a media key
  return d;
}
const finite = n => (isFinite(n) && n > 0 ? n : 0);
function wire(d) {
  if (!ctx || d.gain) return;
  try { d.gain = ctx.createGain(); d.gain.gain.value = d.level; d.trim = ctx.createGain(); d.trim.gain.value = d.even; ctx.createMediaElementSource(d.audio).connect(d.trim); d.trim.connect(d.gain); d.gain.connect(master); }
  catch (e) { d.gain = null; }
}
// Versions of one song are nearly the same sound: a straight crossfade is never louder than the louder of the two. Other songs: equal power.
function level(d, to, seconds, straight) {
  const from = d.gain ? d.gain.gain.value : d.level, up = to > from;
  const at = p => straight ? from + (to - from) * p : up ? from + (to - from) * Math.sin(p * Math.PI / 2) : to + (from - to) * Math.cos(p * Math.PI / 2);
  d.level = to;
  if (d.gain) {
    const g = d.gain.gain, curve = new Float32Array(64);
    g.cancelScheduledValues(0);
    if (!seconds) { g.value = to; return; }
    for (let i = 0; i < 64; i++) curve[i] = at(i / 63);
    try { g.setValueCurveAtTime(curve, ctx.currentTime + 0.005, seconds); } catch (e) { g.value = to; }
    return;
  }
  const t0 = performance.now(), v = () => (Z.muted ? 0 : Math.pow(Z.volume, 2) * ducked);
  const id = setInterval(() => { const p = seconds ? Math.min(1, (performance.now() - t0) / 1000 / seconds) : 1; d.audio.volume = at(p) * v() * d.even; if (p >= 1 || d.dead) clearInterval(id); }, 20);
}
// ---- the versions of one song, equally loud: only the player's own gain changes, no file does
const TOP = -1, REACH = 12;                                           // dBFS that a louder-made version may peak at; a version this much quieter than the loudest does not pull the others down
const times10 = db => Math.pow(10, db / 20);
const loudKey = c => { const v = versionOf(c); return place(c) + '@' + ((v || {}).created || ''); };
const evens = slug => { const s = songOf(slug); return s ? s.remixes.reduce((all, r) => all.concat(hear(r).map(v => ({slug, letter: r.letter, version: v.version}))), []) : []; };
/** What a version's own loudness is changed by, in dB: null while the song's versions are not all measured, and for a file that cannot be. */
function evenOut(c) {
  const all = evens(c.slug).map(x => Z.loud[loudKey(x)]), m = Z.loud[loudKey(c)];
  if (all.length < 2 || !m || m.lufs == null || all.some(x => !x)) return null;
  const known = all.filter(x => x.lufs != null), reach = x => x.lufs + (sound.no ? 0 : Math.max(0, TOP - x.peak)), top = Math.max(...known.map(x => x.lufs));
  if (known.length < 2) return null;
  const to = Math.min(top, ...known.map(reach).filter(x => x > top - REACH));
  return Math.min(to, reach(m)) - m.lufs;
}
const matching = c => Z.even && (Z.mode !== 'radio' || Z.compared === c.slug);
function evenBy(c) { return (matching(c) && evenOut(c)) || 0; }
function even() {                                                     // slowly, so that nobody hears a step
  for (const d of [deck, coming]) if (d && !d.dead) {
    const to = times10(evenBy(d.c)); if (Math.abs(to - d.even) < 0.001) continue;
    if (d.trim) { d.even = to; d.trim.gain.setTargetAtTime(to, ctx.currentTime, 0.25); continue; }
    const from = d.even, t0 = performance.now(); clearInterval(d.easing);
    d.easing = setInterval(() => { const p = Math.min(1, (performance.now() - t0) / 700); d.even = from + (to - from) * p; volume(); if (p >= 1 || d.dead) clearInterval(d.easing); }, 20);
  }
}
let measuring = '';
/** Asks for the loudness of every version of a song, one after the other: the one that plays first. */
async function measure(c) {
  if (!Z.even || measuring === c.slug) return;
  const mine = measuring = c.slug, todo = () => [c].concat(evens(c.slug)).find(x => !Z.loud[loudKey(x)]);
  let x, some = false;
  while (evens(c.slug).length > 1 && (x = todo())) {
    const k = loudKey(x); some = true;
    try { Z.loud[k] = await ask('GET', 'loudness/' + place(x)); } catch (e) { Z.loud[k] = {lufs: null, peak: null, again: true}; }
    if (measuring !== mine) return;                                   // another song plays by now
  }
  measuring = ''; even(); if (some) { draw(); emit(true); }
}
function evenButton(c) {
  if (evens(c.slug).length < 2 || (Z.mode === 'radio' && Z.compared !== c.slug)) return '';
  const db = evenOut(c), m = Z.loud[loudKey(c)], n = db == null ? 0 : Math.round(db * 10) / 10;
  const what = !Z.even ? '' : measuring === c.slug ? 'measuring…' : db == null ? 'not for this file' : (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(1) + ' dB';
  return btn('even', 'Same loudness' + (what ? ` <small class="ls-db">${what}</small>` : ''), {cls: 'ls-tog', on: Z.even, tip: (Z.even ? 'The versions of this song play equally loud, so that louder does not seem better.' : 'Each version plays as loud as its file is.')
    + ' Only what you hear changes, never a file.' + (m && m.lufs != null ? ' This file has ' + String(m.lufs.toFixed(1)).replace('-', '−') + ' LUFS.' : '')});
}
function drop(d, late) {
  if (!d) return;
  const end = () => { d.dead = true; d.audio.pause(); d.audio.removeAttribute('src'); d.audio.load(); if (d.gain) d.gain.disconnect(); };
  late ? setTimeout(end, late * 1000 + 80) : end();
}
const once = (a, names, ms) => new Promise(ok => {
  const done = e => { clearTimeout(t); names.forEach(n => a.removeEventListener(n, done)); ok(e ? e.type : ''); }, t = setTimeout(done, ms);
  names.forEach(n => a.addEventListener(n, done));
});
/** The song a reload left off at: shown with its length, and played only when asked. */
function prepare() {
  const d = makeDeck(Z.cur); deck = d; measure(Z.cur);
  once(d.audio, ['loadedmetadata', 'error'], 20000).then(() => { if (!d.dead && d === deck && !Z.playing) { Z.dur = finite(d.audio.duration); if (Z.at < Z.dur) d.audio.currentTime = Z.at; times(); emit(true); } });
}

/** Play a version. The same song goes on at the same second with a crossfade; another song starts at its beginning. */
async function start(c, t, keepBack) {
  if (!versionOf(c)) { say('That version is not here any more.', 'bad'); refresh(); return false; }
  sound();
  if (ctx && ctx.state !== 'running') ctx.resume().catch(() => {});
  share('playing');
  const mine = ++seq, was = Z.cur, song = !!was && was.slug === c.slug;
  if (coming) { drop(coming); coming = null; }
  if (deck && same(deck.c, c) && !deck.audio.error) {
    wire(deck); level(deck, 1, 0);
    if (t != null) deck.audio.currentTime = t; else if (deck.audio.ended) deck.audio.currentTime = 0;
    Z.playing = true; Z.cur = c; measure(c);
    return begin(deck, mine);
  }
  const follow = song && t == null;
  const d = coming = makeDeck(c);
  sound(); wire(d); d.level = 0; if (d.gain) d.gain.gain.value = 0; else d.audio.volume = 0;
  if (was && !follow && !keepBack && !same(was, c)) { Z.back.push(was); if (Z.back.length > 100) Z.back.shift(); }
  if (!same(was, c)) { Z.draft = ''; Z.draftAt = null; Z.asking = ''; }
  if (!song) { Z.cmp = null; Z.compared = ''; } else if (follow && !same(was, c)) Z.compared = c.slug;
  Z.cur = c; Z.playing = true; Z.busy = true;
  if (!song) { Z.at = t || 0; Z.dur = 0; } else if (t != null) Z.at = t;
  changed(); loadNotes(); measure(c);
  const asked = d.audio.play();                                        // now, while the click still counts for the browser: silent until it is in place
  const why = asked ? asked.then(() => '', e => (e && e.name) || 'Error') : Promise.resolve('');
  let got = d.audio.readyState >= 1 ? 'loadedmetadata' : await once(d.audio, ['loadedmetadata', 'error'], 30000);
  if (mine !== seq) return false;
  if (got !== 'loadedmetadata' && !d.wav && !/\.wav$/i.test((versionOf(c) || {}).file || '')) {        // an AIFF, or an M4A with Apple Lossless in it: HypnoMix makes a WAV copy to listen to
    d.wav = true; d.audio.src = urlOf(c, true); d.audio.play().catch(() => {});
    got = await once(d.audio, ['loadedmetadata', 'error'], 60000);
    if (mine !== seq) return false;
  }
  if (got !== 'loadedmetadata') {
    coming = null; drop(deck); deck = null; Z.playing = Z.busy = false; changed();
    const kind = ((versionOf(c) || {}).file || '').split('.').pop().toUpperCase(), known = d.audio.error && d.audio.error.code === 4;
    drop(d);
    if (d.wav) try { await ask('GET', urlOf(c, true).slice(API.length), undefined, {Range: 'bytes=0-0'}); } catch (e) { say(e.message, 'bad'); return false; }     // the server knows why
    say(known ? 'This ' + kind + ' file cannot be played here. It may be damaged, or this browser does not know the format.' : 'That song could not be loaded. Is its disk still there?', 'bad');
    return false;
  }
  const old = deck && deck.audio.src && !deck.dead ? deck : null, length = finite(d.audio.duration);
  let to = follow ? (old ? old.audio.currentTime + (old.audio.paused ? 0 : lead) : Z.at) : (t || 0);
  if (length && to > length - 0.25) to = 0;
  if (to) {
    const t0 = performance.now(); d.audio.currentTime = to; await once(d.audio, ['seeked'], 5000);
    if (LATE) lead = Math.min(0.8, START + (performance.now() - t0) / 1000);
  }
  const refused = await Promise.race([why, wait(5000).then(() => '')]);
  if (mine !== seq) return false;
  if (refused === 'NotAllowedError') { Z.playing = false; say('Press Play to start.'); }
  if (follow && old && !old.audio.paused && Z.playing) {               // both run now, the new one silently: bring them together
    if (LATE) await wait(START * 1000);                                // its sound begins only now
    else for (let n = 0; n < 3; n++) {
      const off = old.audio.currentTime - d.audio.currentTime;
      if (Math.abs(off) < 0.03 || old.audio.ended || old.audio.currentTime > length - 0.5) break;
      d.audio.currentTime = old.audio.currentTime + 0.03;
      await once(d.audio, ['seeked'], 3000); await wait(40);
      if (mine !== seq) return false;
    }
    if (mine !== seq) return false;
  }
  const fade = !old || old.audio.paused || !Z.playing ? 0 : song ? FADE : CUT;
  deck = d; coming = null; Z.busy = false; Z.dur = length;
  level(d, 1, fade || 0.02, follow); even();
  if (old) { level(old, 0, fade, follow); drop(old, fade); }
  if (!Z.playing) d.audio.pause();
  tick(); changed();
  return Z.playing;
}
async function begin(d, mine) {
  changed();
  try { await d.audio.play(); } catch (e) {
    if (mine !== seq) return false;
    Z.playing = false; changed();
    if (e && e.name === 'NotAllowedError') say('Press Play to start.');
    else if (e && e.name !== 'AbortError') { const c = d.c; drop(d); deck = null; return start(c, Z.at); }
    return false;
  }
  return true;
}
/** play(): go on. play(slug): what plays first in that song. play(slug, letter, version, t): just that. */
async function play(slug, letter, version, t) {
  if (!Z.loaded) await refresh();
  if (slug == null) {
    if (!Z.cur) { const c = Z.order[0]; return c ? start(c, 0) : false; }
    return start(Z.cur, deck && same(deck.c, Z.cur) ? null : Z.at);
  }
  const s = songOf(slug); if (!s) { await refresh(); }
  const here = songOf(slug); if (!here) { say('That song is not here any more.', 'bad'); return false; }
  const r = letter ? takeOf(slug, letter) : here.remixes.find(x => firstOf(x)), v = r && (version != null ? r.versions.find(x => x.version === String(version).replace(/^v(?=\d)/, '')) : firstOf(r));
  if (!v) { say('That version is not here any more.', 'bad'); return false; }
  return start({slug, letter: r.letter, version: v.version}, typeof t === 'number' ? t : null);
}
function pause() { Z.playing = false; if (deck) deck.audio.pause(); changed(); }
const toggle = () => (Z.playing ? pause() : play());
function seek(t) {
  if (!Z.cur) return;
  t = Math.max(0, Z.dur ? Math.min(t, Z.dur - 0.05) : t); Z.at = t;
  if (deck) { deck.audio.currentTime = t; }
  times(); emit(true);
}
function ended() {
  if (Z.loop === 'one') { deck.audio.currentTime = 0; deck.audio.play().catch(() => {}); return; }
  const c = Z.mode === 'radio' || Z.loop === 'all' ? after(1) : null;
  if (c) return start(c, 0);
  Z.playing = false; Z.at = Z.dur; changed();
}
let told = 0;
function tick() {
  if (deck && !coming) { Z.at = deck.audio.currentTime; if (!Z.dur) Z.dur = finite(deck.audio.duration); }
  if (performance.now() - told < 250) return;
  times(); emit(true);
}
function emit(force) { told = performance.now(); document.dispatchEvent(new CustomEvent('listening:now', {detail: now()})); if (Z.cur) store.set({cur: Z.cur, at: Math.round(Z.at * 10) / 10}); }
function changed() { arrangeIfNew(); draw(); emit(true); meter(); media(); }
const arrangeIfNew = () => { if (!Z.order.length) arrange(); };
function now() {
  const v = versionOf(Z.cur); if (!v) return null;
  const s = songOf(Z.cur.slug), r = takeOf(Z.cur.slug, Z.cur.letter);
  return {slug: s.slug, letter: r.letter, version: v.version, song: s.title, remix: r.name, t: Math.round(Z.at * 100) / 100, duration: Math.round(Z.dur * 100) / 100, rating: v.rating || null, playing: Z.playing, gain: Math.round(evenBy(Z.cur) * 10) / 10};
}
function media() {                                                    // the keyboard's media keys, and the system's own player
  const m = navigator.mediaSession, n = now(); if (!m || !n || !window.MediaMetadata) return;
  try {
    m.metadata = new MediaMetadata({title: n.song, artist: n.remix + ', version ' + n.version, album: 'HypnoMix'}); m.playbackState = n.playing ? 'playing' : 'paused';
    if (!media.set) { media.set = true; for (const [k, f] of [['play', () => play()], ['pause', pause], ['nexttrack', next], ['previoustrack', prev]]) m.setActionHandler(k, f); }
  } catch (e) { /* a browser without it */ }
}

// ---------------------------------------------------------------- a second window or tab: one plays at a time, and both show the same stars and notes
let line2 = null;
try { line2 = new BroadcastChannel('hx.listening'); line2.onmessage = e => { if (e.data === 'playing') { if (Z.playing) pause(); } else if (Z.loaded) { Z.raw = ''; refresh(); } }; } catch (e) { /* an older browser: each window for itself */ }
function share(what) { if (line2) try { line2.postMessage(what); } catch (e) { /* closed */ } }

// ---------------------------------------------------------------- hearing it against the original
function other() {
  if (Z.cmp) return {c: Z.cmp, label: 'Back to ' + short(Z.cmp)};
  const c = Z.cur, s = c && songOf(c.slug), r = c && takeOf(c.slug, c.letter); if (!r) return null;
  const orig = s.remixes.find(x => x !== r && /\b(original|untouched|before)\b/i.test(x.name)) || (/master|rebalanced/i.test(r.name) && s.remixes.find(x => x !== r && /^(mix|main version)$/i.test(x.name)));
  if (orig && firstOf(orig)) return {c: {slug: c.slug, letter: orig.letter, version: firstOf(orig).version}, label: /^mix$/i.test(orig.name) ? 'Compare with the mix' : 'Compare with the original'};
  const vs = hear(r), at = vs.findIndex(v => v.version === c.version), v = vs[at + 1] || (at > 0 ? vs[0] : null);
  return v ? {c: {slug: c.slug, letter: c.letter, version: v.version}, label: 'Compare with v' + v.version} : null;
}
const short = c => { const r = takeOf(c.slug, c.letter); return (Z.cur && Z.cur.letter !== c.letter && r ? r.name + ' ' : '') + 'v' + c.version; };
function compare() { const o = other(); if (!o) return; const back = Z.cmp ? null : Z.cur; Z.cmp = null; start(o.c, null); Z.cmp = back; draw(); }

// ---------------------------------------------------------------- stars, approval, notes
async function rate(c, n) {
  const v = versionOf(c); if (!v) return;
  const was = v.rating, to = was === n || !n ? null : n;
  v.rating = to; draw(); emit(true);
  try { await ask('POST', 'rating/' + place(c), {stars: to}); Z.raw = ''; share('changed'); tell(to ? to + (to === 1 ? ' star' : ' stars') : 'No stars'); }
  catch (e) { v.rating = was; draw(); emit(true); say(e.message, 'bad'); }
}
async function decide(c, what) {
  const r = takeOf(c.slug, c.letter), had = r && r.default;
  try {
    if (what === 'default') await ask('POST', 'remix/' + key(c) + '/default', {version: c.version});
    else await ask('POST', 'review/' + place(c), what === 'decline' ? {approve: false, declined: true} : {approve: what === 'approve'});
  } catch (e) { return say(e.message, 'bad'); }
  Z.raw = ''; share('changed'); await refresh();
  if (what === 'approve') say('Version ' + c.version + ' is approved' + ((versionOf(c) || {}).isDefault ? ' and plays first from now on.' : '.'), '', ['Undo', () => decide(c, 'unapprove')]);
  else if (what === 'decline') say('Not this one: version ' + c.version + ' stays in the list and does not play by itself.', '', ['Undo', () => decide(c, 'unapprove')]);
  else if (what === 'default') say('Version ' + c.version + ' plays first from now on.', '', had && had !== c.version ? ['Undo', () => decide({slug: c.slug, letter: c.letter, version: had}, 'default')] : null);
  else say('Version ' + c.version + ' waits for your OK again.');
}
const noteTime = () => (Z.timed ? (Z.draftAt == null ? Z.at : Z.draftAt) : null);
async function addNote() {
  const c = Z.cur, text = Z.draft.trim(); if (!c) return;
  if (!text) { const f = Z.el && Z.el.querySelector('.ls-draft'); if (f) f.focus(); return; }
  const t = noteTime();
  try {
    const got = await ask('POST', 'comments/' + place(c), {text, t: t == null ? null : Math.round(t * 100) / 100});
    (Z.notes[place(c)] = Z.notes[place(c)] || []).push(got.comment);
    const v = versionOf(c); if (v) v.commentCount++;
    if (same(c, Z.cur)) { Z.draft = ''; Z.draftAt = null; }
    Z.raw = ''; share('changed'); draw(); tell('Note saved');
    const f = Z.el && Z.el.querySelector('.ls-draft'); if (f) f.focus({preventScroll: true});
  } catch (e) { say(e.message, 'bad'); }
}
async function dropNote(id) {
  const c = Z.cur; Z.asking = '';
  try {
    await ask('DELETE', 'comments/' + place(c) + '/' + id);
    Z.notes[place(c)] = (Z.notes[place(c)] || []).filter(n => n.id !== id);
    const v = versionOf(c); if (v) v.commentCount = Math.max(0, v.commentCount - 1);
    Z.raw = ''; share('changed'); draw(); tell('Note deleted');
  } catch (e) { draw(); say(e.message, 'bad'); }
}
const canSpeak = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
async function speak() {
  if (Z.spoken) { Z.spoken.stop(); return; }
  const c = Z.cur, t = noteTime(); if (!c) return;
  let mic;
  try { mic = await navigator.mediaDevices.getUserMedia({audio: true}); }
  catch (e) { return say(e && e.name === 'NotFoundError' ? 'No microphone was found.' : 'HypnoMix may not use the microphone. Allow it in the browser or in the system settings, then try again.', 'bad'); }
  const kind = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus'].find(k => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(k));
  const rec = new MediaRecorder(mic, Object.assign({audioBitsPerSecond: 64000}, kind ? {mimeType: kind} : {})), parts = [], t0 = performance.now();
  const end = setTimeout(() => rec.state !== 'inactive' && rec.stop(), MAX_SPOKEN * 1000);
  const count = setInterval(() => { const b = Z.el && Z.el.querySelector('[data-spoken]'); if (b) b.textContent = clock((performance.now() - t0) / 1000); }, 500);
  rec.ondataavailable = e => { if (e.data && e.data.size) parts.push(e.data); };
  rec.onstop = async () => {
    clearTimeout(end); clearInterval(count); mic.getTracks().forEach(x => x.stop()); duck(false); Z.spoken = null; draw();
    const long = (performance.now() - t0) / 1000, blob = new Blob(parts, {type: (rec.mimeType || kind || 'audio/webm').split(';')[0]});
    if (!blob.size) return say('Nothing was recorded.', 'bad');
    try {
      const v = await ask('POST', 'voice/' + place(c) + (t == null ? '' : '?t=' + t.toFixed(2)), blob, {'Content-Type': blob.type});
      const got = await ask('POST', 'comments/' + place(c), {text: Z.draft.trim() || 'Spoken note (' + clock(long) + ')', t: t == null ? null : Math.round(t * 100) / 100, voice: v.id});
      (Z.notes[place(c)] = Z.notes[place(c)] || []).push(got.comment); Z.draft = ''; Z.draftAt = null; Z.raw = ''; draw(); refresh();
    } catch (e) { say(e.message, 'bad'); }
  };
  rec.start(1000); Z.spoken = {stop: () => rec.state !== 'inactive' && rec.stop()}; duck(true); draw();
}
let voice = null;
function hearVoice(id) {
  if (voice) { const was = voice; voice = null; was.a.pause(); duck(false); if (was.id === id) return draw(); }
  const a = new Audio(API + 'voice/' + encodeURIComponent(id)), mine = voice = {id, a}, end = () => { if (voice === mine) { voice = null; duck(false); draw(); } };
  a.onended = end; a.onerror = () => { end(); say('That recording cannot be played here.', 'bad'); };
  duck(true); a.play().catch(end); draw();
}

// ---------------------------------------------------------------- orders for the AI agent
async function openSendJob(o) {
  o = o || {};
  if (!Z.loaded) await refresh();
  const c = o.slug && versionOf(o) ? {slug: o.slug, letter: o.letter, version: String(o.version)} : Z.cur;
  if (!versionOf(c)) { say('Pick a song first, then send it to be fixed.'); return false; }
  const t = typeof o.t === 'number' ? o.t : same(c, Z.cur) && Z.at > 0.5 ? Z.at : null;
  Z.box = {c, kind: o.kind === 'next' ? 'next' : 'fix', note: o.note || '', t, timed: t != null, off: {}, busy: false, error: '', from: document.activeElement, key: Date.now().toString(36) + Math.random().toString(36).slice(2)};
  drawBox(true);
  if (!Z.notes[place(c)]) { try { Z.notes[place(c)] = (await ask('GET', 'comments/' + place(c))).comments || []; } catch (e) { /* the box works without them */ } drawBox(); }
  return true;
}
function closeBox() {
  const b = Z.box; Z.box = null; drawBox();
  if (b && b.from && b.from.isConnected && b.from.focus) b.from.focus({preventScroll: true});
}
async function send() {
  const b = Z.box; if (!b || b.busy) return;
  const ids = (Z.notes[place(b.c)] || []).filter(n => !b.off[n.id]).map(n => n.id), said = b.note.trim();
  if (b.kind === 'fix' && !said && !ids.length) { b.error = 'Write what to change, or choose a note.'; drawBox(); const f = document.querySelector('#ls-box textarea'); if (f) f.focus(); return; }
  b.busy = true; b.error = ''; drawBox();
  try {
    const note = said && b.timed && b.t != null ? 'At ' + clock(b.t) + ': ' + said : said;
    await ask('POST', 'jobs', {kind: b.kind, slug: b.c.slug, letter: b.c.letter, version: b.c.version, note, commentIds: ids}, {'Idempotency-Key': b.key});
    closeBox(); share('changed'); await refresh();
    say(Z.agent && Z.agent.ready ? 'Sent. You can keep listening.' : Z.agent && Z.agent.found === false ? 'Your order is kept.' : 'Your order is kept. It starts once the AI agent is switched on.');
  } catch (e) { b.busy = false; b.error = e.message; b.key += '1'; drawBox(); }
}
async function agent(on, how) {
  const b = Z.box; if (b) { b.busy = true; drawBox(); }
  try { Z.agent = await ask('POST', 'agent', Object.assign({on}, how)); Z.raw = ''; if (b) b.error = ''; }
  catch (e) { if (b) b.error = e.message; else say(e.message, 'bad'); }
  if (b) b.busy = false;
  drawBox(); draw();
}
async function takeBack(id) { try { await ask('DELETE', 'jobs/' + id); } catch (e) { say(e.message, 'bad'); } refresh(); }
function hide(id) { Z.hidden = Z.hidden.concat(id).slice(-200); store.set({hidden: Z.hidden}); draw(); tellJobs(); }
async function playResult(j) { await refresh(); hide(j.id); return play(j.slug, j.resultLetter || j.letter, j.resultVersion); }

// ---------------------------------------------------------------- the folder that is shown, and songs dropped here
async function folder(body) {
  try { const o = await ask('POST', 'folder', body); if (o.cancelled) return; Z.folderBox = false; take(o); Z.open = {}; draw(); }
  catch (e) { if (e.status === 409) { Z.canChoose = false; Z.folderBox = true; draw(); } say(e.message, 'bad'); }
}
async function add(files) {
  files = Array.from(files || []); let last = null;
  const songs = files.filter(f => /\.(wav|aiff?|flac|mp3|m4a)$/i.test(f.name));
  if (!songs.length) return say('Drop a song: a WAV, AIFF, FLAC, MP3 or M4A file.', 'bad');
  for (let i = 0; i < songs.length; i++) {
    say('Adding ' + songs[i].name + (songs.length > 1 ? ' (' + (i + 1) + ' of ' + songs.length + ')' : '') + '…', 'stay');
    try { last = await ask('POST', 'upload?name=' + encodeURIComponent(songs[i].name) + '&changed=' + (songs[i].lastModified || 0), songs[i], {'Content-Type': 'application/octet-stream'}); }
    catch (e) { await refresh(); return say(songs[i].name + ': ' + e.message, 'bad'); }
  }
  Z.q = ''; Z.filter = 'all'; await refresh();
  if (last) { Z.open[last.slug] = true; draw(); say(songs.length > 1 ? songs.length + ' songs are in.' : last.song + ' is in.', '', ['Play', () => play(last.slug, last.letter, last.version, 0)]); }
}
function addSong() { const f = document.createElement('input'); f.type = 'file'; f.multiple = true; f.accept = '.wav,.aif,.aiff,.flac,.mp3,.m4a,audio/*'; f.onchange = () => add(f.files); f.click(); }

// ---------------------------------------------------------------- how it looks: the page's own colours, sizes by the page's text size
const CSS = `
.ls,.ls-bar,#ls-box,#ls-toast{--ls-ink:var(--tx0,var(--ink,#f2f5fa));--ls-soft:var(--tx2,var(--mute,#9ca7b8));--ls-line:var(--line,#283140);--ls-line2:var(--line2,#374357);--ls-1:var(--bg1,#161a22);--ls-2:var(--bg2,#1d222c);--ls-3:var(--bg3,#242b38);--ls-acc:var(--acc,#f5a623);--ls-on:var(--acc-ink,#140d02);--ls-tint:var(--acc-bg,rgba(245,166,35,.16));
font-size:max(.8rem,13.5px);line-height:1.45;color:var(--ls-ink);text-align:left}
[data-theme=high-contrast] .ls,[data-theme=high-contrast] .ls-bar{--ls-rail:#757575}
.ls *,.ls-bar *,#ls-box *,#ls-toast *{box-sizing:border-box}
.ls [hidden],.ls-bar [hidden],#ls-box [hidden]{display:none!important}
.ls button,.ls-bar button,#ls-box button,#ls-toast button{font:inherit;color:var(--ls-ink);background:var(--ls-3);border:1px solid var(--ls-line2);border-radius:.5em;padding:.35em .8em;min-height:2.3em;min-width:0;margin:0;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:.4em;box-shadow:none;max-width:100%}
.ls button:hover,.ls-bar button:hover,#ls-box button:hover,#ls-toast button:hover{border-color:var(--ls-acc)}
.ls button:focus-visible,.ls-bar button:focus-visible,#ls-box button:focus-visible,#ls-toast button:focus-visible,.ls input:focus-visible,.ls-bar input:focus-visible,#ls-box input:focus-visible,.ls textarea:focus-visible,#ls-box textarea:focus-visible{outline:2px solid var(--focus,#fbbf24);outline-offset:2px}
.ls svg,.ls-bar svg,#ls-box svg,#ls-toast svg{flex:none;display:block}
.ls button.ls-main1,.ls-bar button.ls-main1,#ls-box button.ls-main1,#ls-toast button.ls-main1{background:var(--ls-acc);border-color:var(--ls-acc);color:var(--ls-on);font-weight:650}
.ls button.ls-bare,.ls-bar button.ls-bare,#ls-box button.ls-bare,#ls-toast button.ls-bare{background:none;border-color:transparent}
.ls button.ls-bare:hover,.ls-bar button.ls-bare:hover{background:var(--ls-3)}
.ls button.ls-ic,.ls-bar button.ls-ic,#ls-box button.ls-ic,#ls-toast button.ls-ic{padding:0;width:2.3em;flex:none}
.ls button:disabled,.ls-bar button:disabled,#ls-box button:disabled{opacity:.5;cursor:default}
.ls button[aria-pressed=true].ls-tog,.ls-bar button[aria-pressed=true].ls-tog{background:var(--ls-tint);border-color:var(--ls-acc)}
.ls input.ls-in,.ls textarea,#ls-box textarea,#ls-box input.ls-in{font:inherit;color:var(--ls-ink);background:var(--bg0,var(--bg,#0f1217));border:1px solid var(--ls-line2);border-radius:.5em;padding:.45em .7em;min-width:0;width:100%;margin:0;flex:1 1 auto;min-height:2.3em}
.ls textarea,#ls-box textarea{resize:vertical;display:block}
.ls p,.ls h3,.ls h4,.ls ul,#ls-box p,#ls-box h3{margin:0;padding:0}
.ls ul{list-style:none}
.ls-soft{color:var(--ls-soft)}
.ls-head,.ls-line,.ls-pills{display:flex;flex-wrap:wrap;gap:.5em;align-items:center}
.ls-head{justify-content:space-between;margin-bottom:.9em}
.ls-seg{display:inline-flex;border:1px solid var(--ls-line2);border-radius:.6em;padding:.15em;background:var(--ls-1)}
.ls .ls-seg button{border:0;background:none;border-radius:.45em;color:var(--ls-soft)}
.ls .ls-seg button[aria-pressed=true]{background:var(--ls-3);color:var(--ls-ink);font-weight:650;box-shadow:inset 0 0 0 1px var(--ls-line2)}
.ls-folder{max-width:16em}.ls-folder span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.ls-panel{display:grid;grid-template-columns:minmax(0,1fr);gap:.8em;background:var(--ls-1);border:1px solid var(--ls-line);border-radius:.7em;padding:.9em;margin-bottom:.9em}
.ls-panel>:empty{display:none}
.ls-body{display:flex;flex-direction:column;gap:1em}
.ls-body>*{min-width:0}
.ls-side{order:-1}
.ls.ls-wide .ls-body{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,25em);align-items:start}
.ls.ls-wide .ls-side{order:2;position:sticky;top:calc(var(--hh,49px) + 12px)}
.ls.ls-radio .ls-side{order:-1}
.ls.ls-radio.ls-wide .ls-body{grid-template-columns:minmax(0,3fr) minmax(0,2fr)}
.ls-now{display:grid;grid-template-columns:auto minmax(0,1fr);gap:.8em;align-items:center}
.ls-now>.ls-all{grid-column:1/-1}
.ls-tile{width:3.4em;height:3.4em;border-radius:.7em;display:grid;place-items:center;font-weight:750;font-size:1.05em;background:var(--c,#e8a33d);color:var(--ci,#140d02)}
.ls-radio .ls-tile{width:5em;height:5em;font-size:1.5em;border-radius:.8em}
.ls h3{font-size:1.25em;line-height:1.25;overflow-wrap:anywhere;font-weight:700}
.ls-radio .ls-now h3{font-size:1.6em}
.ls-sub{overflow-wrap:anywhere}
.ls-chip{display:inline-block;font-size:.85em;padding:.08em .55em;border-radius:1em;border:1px solid var(--ls-line2);color:var(--ls-soft);white-space:nowrap;vertical-align:.06em}
.ls-chip.ls-w{border-color:var(--ls-acc);background:var(--ls-tint);color:var(--ls-ink)}
.ls-stars{display:inline-flex;gap:0;flex:none}
.ls .ls-stars button,.ls-bar .ls-stars button{background:none;border:0;padding:0;width:max(1.75em,24px);min-height:max(2em,24px);color:var(--ls-line2)}
.ls .ls-stars button svg,.ls-bar .ls-stars button svg{stroke:var(--ls-soft);stroke-width:1.2;fill:none}
.ls .ls-stars button.ls-lit svg,.ls-bar .ls-stars button.ls-lit svg{fill:var(--ls-acc);stroke:var(--ls-acc)}
.ls .ls-stars button:hover svg,.ls-bar .ls-stars button:hover svg{stroke:var(--ls-acc);stroke-width:2}
.ls-seek{display:flex;align-items:center;gap:.6em;min-width:0;font-variant-numeric:tabular-nums}
.ls-seek span{color:var(--ls-soft);flex:none;min-width:2.6em}.ls-seek span:last-child{text-align:right}
.ls input[type=range],.ls-bar input[type=range]{font:inherit;-webkit-appearance:none;appearance:none;flex:1 1 0;width:100%;min-width:0;height:1.8em;margin:0;padding:0;background:none;border:0;box-shadow:none;cursor:pointer;border-radius:.4em}
.ls input[type=range]::-webkit-slider-runnable-track,.ls-bar input[type=range]::-webkit-slider-runnable-track{height:.36em;border-radius:1em;background:linear-gradient(90deg,var(--ls-acc) var(--p,0%),var(--ls-rail,var(--ls-line2)) var(--p,0%))}
.ls input[type=range]::-webkit-slider-thumb,.ls-bar input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;appearance:none;width:1em;height:1em;margin-top:-.32em;border-radius:50%;background:var(--ls-ink);border:2px solid var(--ls-acc)}
.ls input[type=range]::-moz-range-track,.ls-bar input[type=range]::-moz-range-track{height:.36em;border-radius:1em;background:linear-gradient(90deg,var(--ls-acc) var(--p,0%),var(--ls-rail,var(--ls-line2)) var(--p,0%))}
.ls input[type=range]::-moz-range-thumb,.ls-bar input[type=range]::-moz-range-thumb{width:.8em;height:.8em;border-radius:50%;background:var(--ls-ink);border:2px solid var(--ls-acc)}
.ls-tr{display:flex;align-items:center;justify-content:center;gap:.35em;flex:none}
.ls .ls-tr .ls-playb,.ls-bar .ls-tr .ls-playb{width:2.7em;min-height:2.7em;height:2.7em;border-radius:50%;padding:0;background:var(--ls-acc);border-color:var(--ls-acc);color:var(--ls-on)}
.ls .ls-big .ls-playb{width:3.8em;height:3.8em;font-size:1.1em}
.ls-db{color:var(--ls-soft);font-size:.92em;font-variant-numeric:tabular-nums}
.ls-meter{display:block;width:100%;height:1.1em}
.ls-notes li{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:.15em .6em;align-items:start;padding:.5em 0;border-top:1px solid var(--ls-line)}
.ls-notes li p{overflow-wrap:anywhere;white-space:pre-wrap;padding-top:.35em}
.ls .ls-at{min-height:2em;padding:.1em .55em;font-variant-numeric:tabular-nums}
.ls-song{border-top:1px solid var(--ls-line)}.ls-song:last-child{border-bottom:1px solid var(--ls-line)}
.ls-row{display:flex;align-items:center;gap:.5em;padding:.35em 0}
.ls .ls-openb{flex:1 1 0;display:flex;justify-content:flex-start;text-align:left;background:none;border-color:transparent;padding:.35em .5em}
.ls .ls-openb:hover{background:var(--ls-1)}
.ls-openb .ls-name{flex:1 1 0;min-width:0;display:block}
.ls-openb b{display:block;overflow-wrap:anywhere;font-weight:650}
.ls-openb small{display:block;font-size:.9em;color:var(--ls-soft)}
.ls-openb>svg{transition:transform .15s;color:var(--ls-soft)}.ls-openb[aria-expanded=true]>svg{transform:rotate(90deg)}
.ls .ls-song.ls-cur .ls-row .ls-ic{border-color:var(--ls-acc);background:var(--ls-tint)}
.ls-take{margin:0 0 .8em 1.1em;padding-left:1em;border-left:2px solid var(--c,var(--ls-line2))}
.ls h4{font-size:1em;font-weight:650;padding:.3em 0;overflow-wrap:anywhere}
.ls-v{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:.1em .7em;align-items:center;padding:.3em .4em;border-radius:.5em}
.ls-v.ls-cur{background:var(--ls-tint)}
.ls-v>button{min-width:4.6em;justify-content:flex-start}
.ls-v p{overflow-wrap:anywhere}
.ls-v .ls-tools{display:flex;align-items:center;gap:.4em;flex-wrap:wrap;justify-content:flex-end}
.ls.ls-thin .ls-v{grid-template-columns:auto minmax(0,1fr)}.ls.ls-thin .ls-v .ls-tools{grid-column:1/-1}
.ls.ls-thin .ls-take{margin-left:.2em;padding-left:.6em}
.ls .ls-pills button{border-radius:2em;min-height:2.1em;padding:.2em .85em;background:var(--ls-1);color:var(--ls-soft)}
.ls .ls-pills button[aria-pressed=true]{background:var(--ls-tint);border-color:var(--ls-acc);color:var(--ls-ink);font-weight:650}
.ls-find{display:grid;gap:.6em;margin-bottom:.7em}
.ls-orders>div{display:flex;flex-wrap:wrap;gap:.3em .7em;align-items:center;background:var(--ls-1);border:1px solid var(--ls-line);border-left:3px solid var(--ls-acc);border-radius:.6em;padding:.6em .8em;margin-bottom:.6em}
.ls-orders .ls-t{flex:1 1 14em;min-width:0;overflow-wrap:anywhere}
.ls-spin{width:1em;height:1em;border:2px solid var(--ls-line2);border-top-color:var(--ls-acc);border-radius:50%;animation:ls-turn 1s linear infinite;flex:none}
@keyframes ls-turn{to{transform:rotate(360deg)}}
.ls-empty{text-align:center;padding:2.6em 1.2em;border:2px dashed var(--ls-line2);border-radius:1em}
.ls-empty>*+*{margin-top:.8em!important}.ls-empty .ls-line{justify-content:center}
.ls.ls-over .ls-empty,.ls.ls-over{outline:2px dashed var(--ls-acc);outline-offset:4px;border-radius:.6em}
.ls-bar{display:grid;grid-template-columns:auto minmax(7em,14em) minmax(8em,1fr) auto auto auto;gap:.4em 1em;align-items:center;padding:.5em 1em;background:var(--ls-1);border-top:1px solid var(--ls-line);width:100%}
.ls-bar .ls-what{background:none;border-color:transparent;display:block;text-align:left;padding:.1em .4em;min-height:0;overflow:hidden}
.ls-bar .ls-what b,.ls-bar .ls-what span{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ls-bar .ls-what b{font-weight:650}.ls-bar .ls-what span{color:var(--ls-soft);font-size:.92em}
.ls-vol{display:flex;align-items:center;gap:.2em;width:8.5em}
.ls-bar.ls-mid{grid-template-columns:auto minmax(0,1fr) auto auto auto;padding-top:.3em}
.ls-bar.ls-mid .ls-seek{grid-column:1/-1;grid-row:1}
.ls-bar.ls-slim .ls-vol{width:auto}.ls-bar.ls-slim .ls-vol input{display:none}
.ls-bar.ls-thin{grid-template-columns:minmax(0,1fr) auto;gap:.1em .6em;padding:.4em .7em}
.ls-bar.ls-thin .ls-seek{grid-column:1/-1;grid-row:2}.ls-bar.ls-thin .ls-what{grid-row:1;grid-column:1}.ls-bar.ls-thin .ls-tr{grid-row:1;grid-column:2}
.ls-bar.ls-thin .ls-stars{grid-row:3;grid-column:1}.ls-bar.ls-thin .ls-fix{grid-row:3;grid-column:2;justify-self:end}.ls-bar.ls-thin .ls-vol{display:none}
#ls-box{position:fixed;display:grid;grid-template-columns:minmax(0,1fr);gap:.8em;right:1em;z-index:44;width:min(30em,calc(100vw - 2em));overflow:auto;background:var(--ls-2);border:1px solid var(--ls-line2);border-radius:.9em;padding:1.1em;box-shadow:0 12px 40px rgba(0,0,0,.45)}
#ls-box h3{font-size:1.15em;font-weight:700}
#ls-box label{display:flex;gap:.55em;align-items:flex-start;overflow-wrap:anywhere;margin:.2em 0}
#ls-box label input{font:inherit;margin:.22em 0 0;flex:none;width:1em;height:1em;accent-color:var(--ls-acc)}
#ls-box fieldset{border:0;margin:0;padding:0;min-width:0}#ls-box legend{padding:0;font-weight:650;margin-bottom:.2em}
#ls-box .ls-pick{max-height:9em;overflow:auto}
#ls-box .ls-foot{position:sticky;bottom:-1.1em;margin:0 -1.1em -1.1em;padding:.6em 1.1em 1.1em;background:var(--ls-2);display:flex;flex-wrap:wrap;gap:.5em;justify-content:flex-end}
#ls-box .ls-agent{background:var(--ls-1);border:1px solid var(--ls-line);border-radius:.6em;padding:.7em .8em}#ls-box .ls-agent>*+*{margin-top:.5em}
.ls-bad{color:var(--hi,var(--bad,#e2705f))}
#ls-toast{position:fixed;left:50%;transform:translateX(-50%);z-index:45;max-width:min(38em,calc(100vw - 2em));width:max-content;display:flex;align-items:center;gap:.7em;background:var(--ls-3);border:1px solid var(--ls-line2);border-radius:.7em;padding:.5em .6em .5em 1em;box-shadow:0 8px 28px rgba(0,0,0,.4)}
#ls-toast:empty{display:none}#ls-toast span{overflow-wrap:anywhere;min-width:0}#ls-toast.ls-err{border-color:var(--hi,#e2705f)}
.ls-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
@media (prefers-reduced-motion:reduce){.ls-spin{animation:none}.ls-openb>svg{transition:none}.ls-meter{display:none}}
`;
function style() {
  if (document.getElementById('ls-css')) return;
  const s = document.createElement('style'); s.id = 'ls-css'; s.textContent = CSS; document.head.appendChild(s);
}

// ---------------------------------------------------------------- drawing: a part is written again only when it changed, and keeps the keyboard where it was
function set(node, html) {
  if (!node || node._was === html) return false;
  const a = document.activeElement, k = a && node.contains(a) ? a.getAttribute('data-k') : null, sel = k && a.matches('textarea,input.ls-in') ? [a.selectionStart, a.selectionEnd] : null;
  node._was = html; node.innerHTML = html;
  if (k) { const b = node.querySelector('[data-k="' + CSS_escape(k) + '"]'); if (b) { b.focus({preventScroll: true}); if (sel) try { b.setSelectionRange(sel[0], sel[1]); } catch (e) { /* not text */ } } }
  return true;
}
const CSS_escape = s => String(s).replace(/["\\]/g, '\\$&');
const btn = (act, inner, o) => { o = o || {}; return `<button type="button" data-a="${act}" data-k="${esc(o.k || act + (o.c ? ':' + o.c : ''))}"${o.c ? ` data-c="${esc(o.c)}"` : ''}${o.cls ? ` class="${o.cls}"` : ''}${o.name ? ` aria-label="${esc(o.name)}" title="${esc(o.tip || o.name)}"` : o.tip ? ` title="${esc(o.tip)}"` : ''}${o.on != null ? ` aria-pressed="${!!o.on}"` : ''}${o.more || ''}>${inner}</button>`; };
const stars = (c, n, where) => `<span class="ls-stars" role="group" aria-label="${n ? 'Rated ' + n + ' of 5 stars' : 'Not rated yet'}">` + [1, 2, 3, 4, 5].map(i =>
  btn('rate', I.star, {c: place(c) + '/' + i, k: where + ':star' + i + ':' + (where === 'list' ? place(c) : ''), cls: i <= n ? 'ls-lit' : '', on: i === n, name: i + (i === 1 ? ' star' : ' stars'), tip: i === n ? 'Take the stars away' : i + (i === 1 ? ' star' : ' stars')})).join('') + '</span>';
const transport = () => '<div class="ls-tr">' + btn('prev', I.prev, {cls: 'ls-bare ls-ic', name: 'Previous', tip: 'Previous (Shift + left arrow)'}) +
  btn('toggle', Z.playing ? I.pause : I.play, {cls: 'ls-playb', name: Z.playing ? 'Pause' : 'Play', tip: (Z.playing ? 'Pause' : 'Play') + ' (space)'}) +
  btn('next', I.next, {cls: 'ls-bare ls-ic', name: 'Next', tip: 'Next (Shift + right arrow)'}) + '</div>';
const scrub = k => `<div class="ls-seek"><span data-t>0:00</span><input type="range" data-seek data-k="${k}" min="0" max="1" step="0.1" value="0" aria-label="Place in the song"><span data-d>0:00</span></div>`;
const ink = hex => { const n = parseInt(String(hex).slice(1), 16); return ((n >> 16) * 299 + (n >> 8 & 255) * 587 + (n & 255) * 114) / 1000 > 140 ? '#140d02' : '#ffffff'; };
const state = (v, r) => (v.declined ? ' <span class="ls-chip">Not this one</span>' : v.pending ? ' <span class="ls-chip ls-w">Waiting for your OK</span>' : (v.approved ? ' <span class="ls-chip">Approved</span>' : '') + (v.isDefault && r.versions.length > 1 ? ' <span class="ls-chip" title="This version plays first">Default</span>' : ''));
const many = (n, one, more) => n + ' ' + (n === 1 ? one : more || one + 's');

function drawHead() {
  const f = Z.folder;
  return '<div class="ls-seg" role="group" aria-label="How to listen">' + btn('mode', 'Songs', {c: 'browser', on: Z.mode === 'browser'}) + btn('mode', 'Radio', {c: 'radio', on: Z.mode === 'radio', tip: 'One song after the other'}) + '</div>' +
    (f ? btn('folders', I.folder + '<span>' + esc(f.name) + '</span>', {cls: 'ls-bare ls-folder', name: 'Folder with your songs: ' + f.name, tip: 'Choose which folder is shown', more: ` aria-expanded="${Z.folderBox}"`}) : '');
}
const pathForm = (act, word) => `<div class="ls-line"><input class="ls-in" data-path data-k="path" type="text" aria-label="The folder's path" placeholder="The folder's path" style="flex:1 1 12em">${btn(act, word)}</div>`;
function drawFolder() {
  const f = Z.folder; if (!Z.folderBox || !f) return '';
  return `<div class="ls-panel"><p>You see the songs in <b>${esc(f.name)}</b>, and what you mixed, mastered or exported with HypnoMix.</p>` +
    (Z.canChoose ? '' : pathForm('typed', 'Show this folder')) +
    '<div class="ls-line">' + (Z.canChoose ? btn('choose', 'Choose another folder', {cls: 'ls-main1'}) : '') + (f.standard ? '' : btn('standard', 'Back to the usual folder')) + btn('addfile', 'Add a song') + btn('folders', 'Close', {k: 'closefolder', cls: 'ls-bare'}) + '</div></div>';
}
/** The orders to show, the newest five: what is open, and what ended in the last three days and was not put away. */
function orders() {
  const a = Z.agent || {}, why = a.ready ? 'It starts in a moment.' : a.found === false ? 'It waits: ' + (a.program || 'T3 Code') + ' was not found on this computer.' : 'It waits: starting an AI agent is off.';
  const recent = Date.now() - 3 * 86400000;
  return Z.jobs.filter(j => isOpen(j) || (!Z.hidden.includes(j.id) && Date.parse(j.doneAt || j.createdAt) > recent)).slice(0, 5).map(j => {
    const what = j.kind === 'next' ? 'a new remix' : 'next version of ' + j.remixName, made = 'v' + j.resultVersion;
    const how = j.status === 'done' ? (j.resultNote || 'It is ready.') : j.status === 'failed' ? (j.error || 'It could not be done.')
      : j.status === 'claimed' ? (j.progress || 'The AI agent is at work.') : j.error || why;
    return {j, id: j.id, status: j.status, song: j.song, what, how, open: isOpen(j), made: j.status === 'done' && j.resultVersion ? made : ''};
  });
}
function drawOrders() {
  const a = Z.agent || {};
  return orders().map(({j, what, how, made}) => {
    return `<div data-job="${esc(j.id)}" data-status="${esc(j.status)}">${j.status === 'claimed' ? '<span class="ls-spin"></span>' : ''}<div class="ls-t"><b>${esc(j.song)}</b>: ${esc(what)}<br><span class="${j.status === 'failed' ? 'ls-bad' : 'ls-soft'}">${esc(how)}</span></div>` +
      (made ? btn('result', I.play + 'Play new ' + esc(made), {c: j.id, cls: 'ls-main1'}) : '') +
      (j.status === 'pending' ? (a.ready || a.found === false ? '' : btn('agentbox', 'Switch it on…', {c: j.id})) + btn('takeback', 'Take it back', {c: j.id, cls: 'ls-bare'}) : '') +
      (isOpen(j) ? '' : btn('hide', I.x, {c: j.id, cls: 'ls-bare ls-ic', name: 'Hide this order'})) + '</div>';
  }).join('');
}
const drawFind = () => `<input class="ls-in" data-q data-k="q" type="search" aria-label="Search your songs" placeholder="Search your songs"><div class="ls-pills" role="group" aria-label="Show">` + FILTERS.map(f => btn('filter', f[1], {c: f[0], on: Z.filter === f[0]})).join('') + '</div>';
const sorry = () => `<p class="ls-soft" style="padding:1em 0">No song fits. ${btn('clear', 'Show all songs')}</p>`;

function drawSongs() {
  const all = songsShown(); if (!all.length) return sorry();
  return all.map(({s, takes}) => {
    const cur = Z.cur && Z.cur.slug === s.slug, open = Z.open[s.slug] != null ? Z.open[s.slug] : Z.filter !== 'all', vs = s.remixes.reduce((n, r) => n + hear(r).length, 0);
    const best = Math.max(0, ...s.remixes.map(r => Math.max(0, ...r.versions.map(v => v.rating || 0)))), todo = s.remixes.some(r => r.versions.some(v => v.pending && !v.declined)), going = cur && Z.playing;
    const c = {slug: s.slug};
    return `<div class="ls-song${cur ? ' ls-cur' : ''}" data-slug="${esc(s.slug)}"><div class="ls-row">` +
      btn('song', going ? I.pause : I.play, {c: s.slug, cls: 'ls-ic', name: (going ? 'Pause ' : 'Play ') + s.title}) +
      btn('open', `<span class="ls-name"><b>${esc(s.title)}</b><small>${s.remixes.length > 1 ? many(s.remixes.length, 'take') + ' · ' : ''}${many(vs, 'version')}${best ? ' · ' + best + '★' : ''}</small></span>${todo ? '<span class="ls-chip ls-w">New</span>' : ''}${I.open}`,
        {c: s.slug, cls: 'ls-openb ls-step', more: ` aria-expanded="${!!open}"`}) + '</div>' +
      (open ? takes.map(r => `<div class="ls-take" style="--c:${esc(r.color)}">${takeName(s, r) ? `<h4>${s.remixes.length > 1 ? esc(r.letter) + ' · ' : ''}${esc(r.name)}</h4>` : ''}${r.blurb ? `<p class="ls-soft">${esc(r.blurb)}</p>` : ''}<ul>` + r.versions.map(v => {
        Object.assign(c, {letter: r.letter, version: v.version});
        const on = same(Z.cur, c), p = place(c), run = on && Z.playing;
        if (v.removed) return `<li class="ls-v"><span class="ls-soft">v${esc(v.version)}</span><p class="ls-soft">The file is not there any more.</p></li>`;
        return `<li class="ls-v${on ? ' ls-cur' : ''}"${on ? ' aria-current="true"' : ''} data-v="${esc(p)}">` + btn('version', (run ? I.pause : I.play) + 'v' + esc(v.version), {c: p, cls: 'ls-step', name: (run ? 'Pause ' : 'Play ') + s.title + ', ' + r.name + ', version ' + v.version}) +
          `<p>${state(v, r)} <span class="ls-soft">${esc([day(v.created), v.note].filter(Boolean).join(' · '))}</span>${Z.advanced && v.name ? `<br><span class="ls-soft" data-file>${esc(v.name)}</span>` : ''}</p><div class="ls-tools">` +
          (v.commentCount ? btn('shownotes', I.note + v.commentCount, {c: p, cls: 'ls-bare', name: many(v.commentCount, 'note') + ' on version ' + v.version}) : '') + stars(c, v.rating, 'list') + '</div></li>';
      }).join('') + '</ul></div>').join('') : '') + '</div>';
  }).join('');
}
function drawQueue() {
  if (!Z.order.length) return sorry();
  const at = Z.cur ? Z.order.findIndex(c => key(c) === key(Z.cur)) : -1, rest = Z.order.slice(at + 1).concat(Z.loop === 'all' && at >= 0 ? Z.order.slice(0, at) : []);
  return '<h4>Up next</h4>' + (rest.length ? rest.slice(0, 25).map(c => {
    const s = songOf(c.slug), r = takeOf(c.slug, c.letter), v = versionOf(c); if (!v) return '';
    return `<div class="ls-song"><div class="ls-row">${btn('version', I.play, {c: place(c), cls: 'ls-ic ls-step', name: 'Play ' + s.title + ', ' + r.name})}<div class="ls-openb" style="flex:1 1 0;min-width:0;padding:.2em .3em"><span class="ls-name"><b>${esc(s.title)}</b><small>${esc(sub(s, r, c.version))}${v.rating ? ' · ' + v.rating + '★' : ''}</small></span></div></div></div>`;
  }).join('') + (rest.length > 25 ? `<p class="ls-soft">and ${rest.length - 25} more</p>` : '') : '<p class="ls-soft">This is the last song.</p>');
}
function drawNow() {
  const c = Z.cur, v = versionOf(c), radio = Z.mode === 'radio';
  if (!v) return `<div class="ls-now"><div class="ls-tile" style="--c:var(--ls-3);--ci:var(--ls-soft)">${I.play}</div><div><h3>Nothing is playing</h3><p class="ls-soft">Pick a song, or press Play.</p></div>${radio || !Z.bar ? '<div class="ls-all ls-big">' + transport() + '</div>' : ''}</div>`;
  const s = songOf(c.slug), r = takeOf(c.slug, c.letter), o = other(), p = place(c);
  return `<div class="ls-now"><div class="ls-tile" style="--c:${esc(r.color)};--ci:${ink(r.color)}" aria-hidden="true">${esc(r.letter)}</div><div><h3>${esc(s.title)}</h3><p class="ls-sub">${esc(sub(s, r, c.version))}${state(v, r)}</p></div>` +
    (radio || !Z.bar ? `<div class="ls-all">${scrub('nowseek')}</div><div class="ls-all ls-line ls-big" style="justify-content:center">` +
      (radio ? btn('shuffle', I.shuffle, {cls: 'ls-ic ls-tog', on: Z.shuffle, name: 'Shuffle'}) : '') + transport() + btn('loop', I.loop + (Z.loop === 'one' ? '1' : ''), {cls: 'ls-ic ls-tog', on: Z.loop !== 'off', name: LOOP_WORD[Z.loop]}) + '</div>' : '') +
    (radio && !reduced() && !sound.no ? '<canvas class="ls-meter ls-all" width="600" height="28" role="img" aria-label="Level, left and right"></canvas>' : '') +
    (v.note ? `<p class="ls-all ls-soft">${esc(v.note)}</p>` : '') +
    `<div class="ls-all ls-line">${stars(c, v.rating, 'now')}${o ? btn('compare', esc(o.label), {cls: 'ls-tog', on: !!Z.cmp, tip: 'The song goes on at the same place'}) : ''}${evenButton(c)}</div>` +
    '<div class="ls-all ls-line">' + (v.pending ? btn('approve', 'Approve', {c: p, cls: 'ls-main1', tip: 'You like this version. No file is changed.'}) + (v.declined ? '' : btn('decline', 'Not this one', {c: p, tip: 'You are not asked about it again. No file is deleted.'})) : '') + (v.isDefault ? '' : btn('default', 'Make default', {c: p, tip: 'This version plays first from now on. The others stay.'})) +
    btn('box', I.send + (v.pending ? 'Send back with a note' : 'Send to fix'), {cls: v.pending ? '' : 'ls-main1', tip: 'Ask an AI agent for a better version while you listen'}) + '</div></div>';
}
function drawCompose() {
  if (!versionOf(Z.cur)) return '';
  if (Z.compact && !Z.more) { const n = (versionOf(Z.cur).commentCount || 0); return btn('more', I.note + (n ? many(n, 'note') : 'Write a note'), {cls: 'ls-bare'}); }
  return `<textarea class="ls-draft" data-k="draft" rows="2" maxlength="4000" aria-label="Your note" placeholder="What do you hear?"></textarea><div class="ls-line" style="margin-top:.5em">` +
    btn('timed', 'At <span data-notet>0:00</span>', {cls: 'ls-tog', on: Z.timed, tip: Z.timed ? 'The note belongs to this second. Click for the whole song.' : 'Click to keep the second you are at'}) +
    btn('note', 'Add note', {cls: ''}) + (canSpeak() ? btn('speak', I.mic + (Z.spoken ? 'Stop <span data-spoken>0:00</span>' : 'Speak'), {cls: 'ls-tog', on: !!Z.spoken, tip: Z.spoken ? 'Stop and keep the recording' : 'Say your note; the music gets quieter meanwhile'}) : '') + '</div>';
}
function drawNotes() {
  const v = versionOf(Z.cur); if (!v || (Z.compact && !Z.more)) return '';
  return (Z.notes[place(Z.cur)] || []).slice().sort((a, b) => (a.t == null ? -1 : a.t) - (b.t == null ? -1 : b.t)).map(n => `<li>` +
    (n.t == null ? '<span class="ls-chip" style="margin-top:.45em">Whole song</span>' : btn('jump', clock(n.t), {c: String(n.t), k: 'jump:' + n.id, cls: 'ls-at', name: 'Go to ' + clock(n.t)})) + `<p>${esc(n.text)}</p><span class="ls-line" style="flex-wrap:nowrap;gap:.2em">` +
    (n.voice ? btn('voice', voice && voice.id === n.voice ? I.pause : I.play, {c: n.voice, cls: 'ls-ic ls-bare', name: voice && voice.id === n.voice ? 'Stop the recording' : 'Hear the recording'}) : '') +
    (Z.asking === n.id ? btn('really', 'Delete', {c: n.id, k: 'del:' + n.id}) : btn('del', I.x, {c: n.id, k: 'del:' + n.id, cls: 'ls-ic ls-bare', name: 'Delete this note'})) + '</span></li>').join('');
}
function drawEmpty() {
  const f = Z.folder || {};
  if (Z.trouble && !Z.loaded) return `<div class="ls-empty"><h3>Your songs could not be loaded</h3><p class="ls-soft">${esc(Z.trouble)}</p><div class="ls-line">${btn('again', 'Try again', {cls: 'ls-main1'})}</div></div>`;
  if (!Z.loaded) return '<p class="ls-soft" role="status">Looking for your songs…</p>';
  const why = f.readable === false ? `HypnoMix may not look into <b>${esc(f.name)}</b> yet. Allow it in System Settings, Privacy &amp; Security, Files and Folders, or choose another folder.`
    : !f.there && !f.standard ? `The folder <b>${esc(f.name)}</b> is not there now. Plug in its disk, or choose another folder.`
      : 'Or choose the folder you keep your songs in. What you mix, master or export with HypnoMix shows up here by itself.';
  return `<div class="ls-empty"><h3>Drop a song here</h3><p class="ls-soft">${why}</p><div class="ls-line">${btn('addfile', 'Pick a song', {cls: 'ls-main1'})}${Z.canChoose ? btn('choose', 'Choose a folder') : ''}${f.standard === false ? btn('standard', 'Back to the usual folder') : ''}</div>${Z.canChoose ? '' : pathForm('typed', 'Show this folder')}</div>`;
}
function drawBar() {
  const c = Z.cur, v = versionOf(c), s = v && songOf(c.slug), r = v && takeOf(c.slug, c.letter), none = !Z.order.length && !v;
  return transport().replace(/data-k="/g, 'data-k="b').replace(/<button /g, none ? '<button disabled ' : '<button ') +
    (v ? btn('show', `<b>${esc(s.title)}</b><span>${esc(sub(s, r, c.version))}</span>`, {cls: 'ls-what', name: 'Now: ' + s.title + ', ' + r.name + ', version ' + c.version}) : `<div class="ls-what"><b>${none ? 'No song yet' : 'Nothing is playing'}</b><span>${none ? 'Add one to start' : 'Press Play to start'}</span></div>`) +
    (v ? scrub('barseek') + stars(c, v.rating, 'bar') : '<span></span><span></span>') +
    `<div class="ls-vol">${btn('mute', Z.muted || !Z.volume ? I.mute : I.loud, {cls: 'ls-bare ls-ic', on: Z.muted, name: Z.muted ? 'Sound on' : 'Sound off'})}<input type="range" data-vol data-k="vol" min="0" max="1" step="0.02" value="0" aria-label="Volume"></div>` +
    (v ? btn('box', I.send + 'Send to fix', {k: 'barbox', cls: 'ls-fix', tip: 'Ask an AI agent for a better version while you listen'}) : '<span></span>');
}

function draw() {
  const r = Z.root;
  if (r && Z.el) {
    const p = r._p, empty = !Z.songs.length;
    r.classList.toggle('ls-radio', Z.mode === 'radio'); r.classList.toggle('ls-compact', Z.compact);
    set(p.head, drawHead()); set(p.folder, drawFolder()); set(p.orders, drawOrders());
    set(p.empty, empty ? drawEmpty() : ''); p.body.hidden = empty;
    if (!empty) {
      set(p.find, drawFind()); const q = p.find.querySelector('[data-q]'); if (q.value !== Z.q) q.value = Z.q;
      set(p.list, Z.mode === 'radio' ? drawQueue() : drawSongs()); set(p.now, drawNow());
      set(p.compose, drawCompose()); const d = p.compose.querySelector('.ls-draft'); if (d && d.value !== Z.draft) d.value = Z.draft;
      set(p.notes, drawNotes());
    }
  }
  if (Z.bar) { set(Z.bar, drawBar()); const m = Z.bar.querySelector('[data-vol]'); if (document.activeElement !== m || m.value === '0') { m.value = Z.volume; } m.style.setProperty('--p', Z.volume * 100 + '%'); }
  times(); drawBox(); meter();
}
function times() {
  const n = noteTime();
  for (const root of [Z.root, Z.bar]) {
    if (!root) continue;
    root.querySelectorAll('[data-t]').forEach(e => { e.textContent = clock(Z.drag == null ? Z.at : Z.drag); });
    root.querySelectorAll('[data-d]').forEach(e => { e.textContent = clock(Z.dur); });
    root.querySelectorAll('[data-notet]').forEach(e => { e.textContent = n == null ? clock(Z.at) : clock(n); });
    root.querySelectorAll('[data-seek]').forEach(e => {
      const at = Z.drag == null ? Z.at : Z.drag; e.max = Z.dur || 1;
      if (Z.drag == null) e.value = at;
      e.style.setProperty('--p', (Z.dur ? Math.min(100, at / Z.dur * 100) : 0) + '%'); e.setAttribute('aria-valuetext', clock(at) + ' of ' + clock(Z.dur));
    });
  }
}
function above() {                                                    // the lowest free line above the player bar
  const b = Z.bar && Z.bar.isConnected && Z.bar.offsetParent !== null || Z.bar && Z.bar.isConnected && getComputedStyle(Z.bar).position === 'fixed' ? Z.bar.getBoundingClientRect() : null;
  return (b && b.height && b.top > innerHeight / 2 && b.top < innerHeight ? innerHeight - b.top : 0) + 12;
}
function drawBox(first) {
  let n = document.getElementById('ls-box'); const b = Z.box;
  if (!b) { if (n) n.remove(); return; }
  if (!n) { n = document.createElement('div'); n.id = 'ls-box'; n.setAttribute('role', 'dialog'); n.setAttribute('aria-labelledby', 'ls-boxt'); (Z.over || document.body).appendChild(n); listen(n); }
  const s = songOf(b.c.slug), r = takeOf(b.c.slug, b.c.letter), v = versionOf(b.c); if (!v) { Z.box = null; n.remove(); return; }
  const notes = Z.notes[place(b.c)] || [], a = Z.agent || {}, off = b.busy ? ' disabled' : '';
  set(n, `<h3 id="ls-boxt">Send to fix</h3><p class="ls-soft">${esc(s.title)} · ${esc(sub(s, r, b.c.version))}${v.rating ? ' · ' + v.rating + '★' : ''}</p>
<fieldset><legend>What do you want?</legend><label><input type="radio" name="ls-kind" value="fix" data-k="kfix"${b.kind === 'fix' ? ' checked' : ''}>Fix this version</label><label><input type="radio" name="ls-kind" value="next" data-k="knext"${b.kind === 'next' ? ' checked' : ''}>Make a new remix of this song</label></fieldset>
<textarea data-k="boxnote" data-box rows="3" maxlength="3900" aria-label="What should change?" placeholder="${b.kind === 'fix' ? 'For example: the voice is too quiet in the chorus' : 'For example: slower, with a warm bass (you can leave this empty)'}"></textarea>` +
    (b.t != null ? `<label><input type="checkbox" data-boxt data-k="boxt"${b.timed ? ' checked' : ''}>This is about ${clock(b.t)}</label>` : '') +
    (notes.length ? `<fieldset><legend>Send these notes too</legend><div class="ls-pick">${notes.map(x => `<label><input type="checkbox" data-pick="${esc(x.id)}" data-k="pick${esc(x.id)}"${b.off[x.id] ? '' : ' checked'}><span>${x.t == null ? '' : '<b>' + clock(x.t) + '</b> '}${esc(x.text)}</span></label>`).join('')}</div></fieldset>` : '') +
    `<div class="ls-agent">` + (a.ready ? `<p>${esc(a.program)} starts right away and works in your folder <b>${esc(a.folder)}</b>. The result is a new version; nothing is overwritten.</p>${btn('agentoff', 'Turn this off', {cls: 'ls-bare', more: off})}`
      : a.found === false ? `<p>Your order is kept. To have it done by itself, HypnoMix needs ${esc(a.program || 'T3 Code')} on this computer, and it was not found.</p>`
        : `<p>Starting an AI agent is <b>off</b>, so your order is kept until you turn it on. ${esc(a.program || 'T3 Code')} would then work on it by itself, in a project folder you choose.</p>` +
          (Z.canChoose || a.folder ? '<div class="ls-line">' + (a.folder ? btn('agenton', 'Turn it on for “' + esc(a.folder) + '”', {more: off}) : '') + (Z.canChoose ? btn('agentpick', a.folder ? 'Another folder…' : 'Turn it on and choose a folder…', {more: off}) : '') + '</div>' : pathForm('agenttyped', 'Turn it on'))) + '</div>' +
    (b.error ? `<p class="ls-bad" role="alert">${esc(b.error)}</p>` : '') +
    `<div class="ls-foot">${btn('boxclose', 'Cancel', {cls: 'ls-bare'})}${btn('send', I.send + (b.busy ? 'One moment…' : 'Send'), {cls: 'ls-main1', more: off})}</div>`);
  const f = n.querySelector('[data-box]'); if (f.value !== b.note) f.value = b.note;
  const up = above(); n.style.bottom = up + 'px'; n.style.maxHeight = 'calc(100vh - ' + (up + 12) + 'px)';
  if (first) f.focus({preventScroll: true});
}

// A short message above the bar, with one thing to do about it. It goes by itself, unless something went wrong.
let toastTimer = null, toastDo = null;
function say(text, kind, act) {
  style();
  let n = document.getElementById('ls-toast');
  if (!n) { n = document.createElement('div'); n.id = 'ls-toast'; n.setAttribute('role', 'status'); n.setAttribute('aria-live', 'polite'); (Z.over || document.body).appendChild(n); listen(n); }
  clearTimeout(toastTimer); toastDo = act ? act[1] : null;
  n.classList.toggle('ls-err', kind === 'bad'); 
  n.innerHTML = text ? `<span>${esc(text)}</span>${act ? btn('toast', esc(act[0]), {cls: 'ls-main1'}) : ''}${btn('toastx', I.x, {cls: 'ls-bare ls-ic', name: 'Close this message'})}` : '';
  const z = Z.root && Z.root.getClientRects().length ? Z.root.getBoundingClientRect() : null, foot = z ? null : document.getElementById('ws-foot');      // over the zone when it is there; never over the chat's message box
  n.style.left = z ? z.left + z.width / 2 + 'px' : '50%'; n.style.maxWidth = z ? Math.min(z.width, 640) + 'px' : '';
  n.style.bottom = (foot && foot.getClientRects().length ? innerHeight - foot.getBoundingClientRect().top + 8 : above()) + 'px';
  if (text && kind !== 'stay') toastTimer = setTimeout(() => say(''), kind === 'bad' ? 12000 : act ? 9000 : 5000);
}
function tell(text) {                                                 // for a screen reader only: the eye has seen it change
  let n = document.getElementById('ls-tell');
  if (!n) { n = document.createElement('div'); n.id = 'ls-tell'; n.className = 'ls-sr'; n.setAttribute('role', 'status'); document.body.appendChild(n); }
  n.textContent = text;
}

// ---------------------------------------------------------------- the level meter: only while it can be seen and moves
let frame = 0;
function meter() {
  if (frame) return;
  const cv = Z.root && Z.root.querySelector('.ls-meter');
  if (!cv || !taps || !Z.playing || document.hidden || reduced() || !cv.offsetParent) return;
  const g = cv.getContext('2d'), buf = new Float32Array(1024), held = [0, 0], css = getComputedStyle(cv), on = css.getPropertyValue('--ls-acc').trim() || '#f5a623', no = css.getPropertyValue('--ls-line').trim() || '#283140';
  const step = () => {
    frame = 0;
    if (!cv.isConnected || !Z.playing || document.hidden || reduced() || !cv.offsetParent) { g.clearRect(0, 0, cv.width, cv.height); return cv.isConnected ? undefined : meter(); }
    taps.forEach((a, n) => {
      a.getFloatTimeDomainData(buf); let top = 0; for (let i = 0; i < buf.length; i++) top = Math.max(top, Math.abs(buf[i]));
      held[n] = Math.max(Math.max(0, Math.min(1, 1 + 20 * Math.log10(top + 1e-6) / 48)), held[n] - 0.02);
      const y = n * 16; g.fillStyle = no; g.fillRect(0, y, cv.width, 11); g.fillStyle = on; g.fillRect(0, y, cv.width * held[n], 11);
    });
    frame = requestAnimationFrame(step);
  };
  frame = requestAnimationFrame(step);
}

// ---------------------------------------------------------------- clicks, typing, keys
const pick = s => { const p = String(s).split('/'); return {slug: p[0], letter: p[1], version: p[2]}; };
const path = b => { const n = b.closest('.ls-line').querySelector('[data-path]'); return n ? n.value.trim() : ''; };
const ACTS = {
  toggle, next, prev, compare, speak, send,
  song: c => { if (Z.cur && Z.cur.slug === c) return toggle(); Z.open[c] = true; play(c, undefined, undefined, 0); },
  open: (c, b) => { Z.open[c] = b.getAttribute('aria-expanded') !== 'true'; draw(); },
  version: c => { c = pick(c); if (same(c, Z.cur)) return toggle(); Z.cmp = null; const s = Z.cur && Z.cur.slug === c.slug && Z.mode !== 'radio'; start(c, s ? null : 0); },
  shownotes: async c => { c = pick(c); if (!same(c, Z.cur)) await start(c, null); Z.more = true; await loadNotes(); draw(); const n = Z.root._p.notes; if (n.scrollIntoView) n.scrollIntoView({block: 'nearest', behavior: reduced() ? 'auto' : 'smooth'}); },
  rate: c => { const p = c.split('/'); rate(pick(c), +p[3]); },
  approve: c => decide(pick(c), 'approve'), decline: c => decide(pick(c), 'decline'), default: c => decide(pick(c), 'default'),
  even: () => { Z.even = !Z.even; store.set({even: Z.even}); if (Z.cur) { for (const k in Z.loud) if (Z.loud[k].again) delete Z.loud[k]; measure(Z.cur); } even(); draw(); tell(Z.even ? 'Versions play equally loud' : 'Each version plays as loud as its file'); },
  mode: c => { Z.mode = c; store.set({mode: c}); even(); draw(); }, filter: c => { Z.filter = c; store.set({filter: c}); arrange(); draw(); },
  clear: () => { Z.q = ''; Z.filter = 'all'; store.set({filter: 'all'}); arrange(); draw(); },
  shuffle: () => { Z.shuffle = !Z.shuffle; store.set({shuffle: Z.shuffle}); arrange(true); draw(); tell(Z.shuffle ? 'Shuffle is on' : 'Shuffle is off'); },
  loop: () => { Z.loop = LOOPS[(LOOPS.indexOf(Z.loop) + 1) % 3]; store.set({loop: Z.loop}); draw(); tell(LOOP_WORD[Z.loop]); },
  mute: () => { Z.muted = !Z.muted; volume(); draw(); },
  folders: () => { Z.folderBox = !Z.folderBox; draw(); }, choose: () => folder({choose: true}), standard: () => folder({standard: true}), typed: (c, b) => folder({folder: path(b)}),
  addfile: addSong,
  again: () => refresh(), more: () => { Z.more = true; draw(); const f = Z.root.querySelector('.ls-draft'); if (f) f.focus(); },
  timed: () => { Z.timed = !Z.timed; if (Z.timed) Z.draftAt = Z.draft ? Z.at : null; draw(); }, note: addNote,
  jump: c => { seek(+c); if (!Z.playing) play(); }, voice: hearVoice, del: c => { Z.asking = c; draw(); setTimeout(() => { if (Z.asking === c) { Z.asking = ''; draw(); } }, 4000); }, really: dropNote,
  box: () => openSendJob(), boxclose: closeBox, agenton: () => agent(true), agentoff: () => agent(false), agentpick: () => agent(true, {choose: true}), agenttyped: (c, b) => agent(true, {folder: path(b)}),
  agentbox: c => { const j = Z.jobs.find(x => x.id === c); if (Z.agent && Z.agent.folder) return agent(true); if (Z.canChoose) return agent(true, {choose: true}); openSendJob(j); },
  takeback: takeBack, hide, result: c => { const j = Z.jobs.find(x => x.id === c); if (j) playResult(j); },
  show: () => { document.dispatchEvent(new CustomEvent('listening:show', {detail: now()})); setTimeout(reveal, 0); },
  toast: () => { const f = toastDo; say(''); if (f) f(); }, toastx: () => say(''),
};
function listen(root) {
  root.addEventListener('click', e => {
    const b = e.target.closest('button[data-a]'); if (!b || b.disabled || !root.contains(b)) return;
    e.stopPropagation(); ACTS[b.dataset.a](b.dataset.c, b);
  });
  root.addEventListener('input', e => {
    const t = e.target;
    if (t.matches('[data-seek]')) { Z.drag = +t.value; times(); }
    else if (t.matches('[data-vol]')) { Z.volume = +t.value; Z.muted = false; t.style.setProperty('--p', Z.volume * 100 + '%'); store.set({volume: Z.volume}); volume(); }
    else if (t.matches('[data-q]')) { Z.q = t.value; arrange(); draw(); }
    else if (t.matches('.ls-draft')) { if (!Z.draft && t.value) Z.draftAt = Z.at; if (!t.value) Z.draftAt = null; Z.draft = t.value; times(); }
    else if (t.matches('[data-box]')) Z.box.note = t.value;
  });
  root.addEventListener('change', e => {
    const t = e.target, b = Z.box;
    if (t.matches('[data-seek]')) { const v = +t.value; Z.drag = null; seek(v); }
    else if (t.matches('[data-vol]')) draw();
    else if (b && t.name === 'ls-kind') { b.kind = t.value; drawBox(); }
    else if (b && t.matches('[data-boxt]')) { b.timed = t.checked; drawBox(); }
    else if (b && t.matches('[data-pick]')) { b.off[t.dataset.pick] = !t.checked; drawBox(); }
  });
  root.addEventListener('keydown', e => {
    if (e.key === 'Escape' && root.id === 'ls-box') { e.preventDefault(); e.stopPropagation(); return closeBox(); }
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { if (e.target.matches('.ls-draft')) { e.preventDefault(); addNote(); } else if (e.target.matches('[data-box]')) { e.preventDefault(); send(); } }
  });
}
/** The song that plays, opened in the list and brought into view. */
function reveal() {
  if (!Z.cur || !Z.root || !seen(Z.root)) return;
  if (Z.mode !== 'radio' && !takesShown(songOf(Z.cur.slug) || {remixes: [], title: ''}).some(r => r.letter === Z.cur.letter)) { Z.q = ''; Z.filter = 'all'; arrange(); }
  Z.open[Z.cur.slug] = true; draw();
  const n = Z.root.querySelector(Z.mode === 'radio' ? '.ls-card' : '.ls-v.ls-cur'); if (n && n.scrollIntoView) n.scrollIntoView({block: 'center', behavior: reduced() ? 'auto' : 'smooth'});
}
const typing = t => !!(t && t.closest && t.closest('textarea,select,[contenteditable=""],[contenteditable=true],input:not([type=range]):not([type=checkbox]):not([type=radio]):not([type=button])'));
const seen = n => !!(n && n.isConnected && n.getClientRects().length);
document.addEventListener('keydown', e => {
  if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || typing(e.target)) return;
  const t = e.target, own = [Z.root, Z.bar].some(r => r && r.contains(t)), free = (t === document.body || t === document.documentElement || t.id === 'main') && seen(Z.root);
  if (!own && !free) return;
  const slider = t.matches && t.matches('input[type=range]'), done = f => { e.preventDefault(); f(); };
  if (e.key === ' ') { if (own && t.closest('button,a,summary,input:not([type=range])')) return; return done(toggle); }        // on a button, space presses the button
  if (e.key >= '1' && e.key <= '5' && Z.cur) return done(() => rate(Z.cur, +e.key));
  if (e.key === '0' && Z.cur) return done(() => rate(Z.cur, 0));
  if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
    const f = e.key === 'ArrowRight' ? 1 : -1;
    if (e.shiftKey) return done(f > 0 ? next : prev);
    if (slider && t.matches('[data-vol]')) return;
    return done(() => seek(Z.at + 5 * f));
  }
  if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !slider && Z.root && Z.root._p.list.contains(t)) {
    const all = [...Z.root._p.list.querySelectorAll('.ls-step')], row = t.closest('.ls-row,.ls-v'), at = all.findIndex(x => x === t || (row && row.contains(x)));
    const to = all[at + (e.key === 'ArrowDown' ? 1 : -1)]; if (to) done(() => to.focus());
  }
});

// ---------------------------------------------------------------- the parts of the page
const sizes = window.ResizeObserver ? new ResizeObserver(all => requestAnimationFrame(() => all.forEach(x => fit(x.target)))) : null;
function fit(n) {
  const em = n.clientWidth / (parseFloat(getComputedStyle(n).fontSize) || 16); if (!em) return;
  if (n === Z.bar) { n.classList.toggle('ls-thin', em < 40); n.classList.toggle('ls-mid', em >= 40 && em < 84); n.classList.toggle('ls-slim', em >= 40 && em < 60); }
  else { n.classList.toggle('ls-wide', em >= 56); n.classList.toggle('ls-thin', em < 30); }
}
function mount(el, o) {
  o = o || {}; style();
  if (!Z.root) {
    const r = Z.root = document.createElement('section'); r.className = 'ls'; r.setAttribute('aria-label', 'Listening Zone');
    r.innerHTML = '<div class="ls-head"></div><div class="ls-fold"></div><div class="ls-orders"></div><div class="ls-none"></div><div class="ls-body"><div><div class="ls-find"></div><div class="ls-list"></div></div><div class="ls-side"><div class="ls-panel"><div class="ls-card"></div><div class="ls-compose"></div><ul class="ls-notes" aria-label="Notes"></ul></div></div></div>';
    const q = s => r.querySelector(s);
    r._p = {head: q('.ls-head'), folder: q('.ls-fold'), orders: q('.ls-orders'), empty: q('.ls-none'), body: q('.ls-body'), find: q('.ls-find'), list: q('.ls-list'), now: q('.ls-card'), compose: q('.ls-compose'), notes: q('.ls-notes')};
    listen(r);
    const files = e => e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files');
    ['dragenter', 'dragover'].forEach(n => r.addEventListener(n, e => { if (files(e)) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'copy'; r.classList.add('ls-over'); } }));
    r.addEventListener('dragleave', e => { if (!r.contains(e.relatedTarget)) r.classList.remove('ls-over'); });
    r.addEventListener('drop', e => { r.classList.remove('ls-over'); if (files(e)) { e.preventDefault(); e.stopPropagation(); add(e.dataTransfer.files); } });
    if (sizes) sizes.observe(r);
  }
  if (o.mode === 'browser' || o.mode === 'radio') Z.mode = o.mode;
  if (o.compact != null) Z.compact = !!o.compact;
  if (o.advanced != null) Z.advanced = !!o.advanced;
  if ('over' in o && o.over !== Z.over) { Z.over = o.over; ['ls-box', 'ls-toast'].forEach(id => { const n = document.getElementById(id); if (n) n.remove(); }); }
  Z.el = el;
  if (Z.root.parentNode !== el) el.appendChild(Z.root);
  fit(Z.root); draw(); refresh();
}
/** Choose a version without playing it: the song is opened in the list, and Play begins with it. */
async function choose(slug, letter, version) {
  await refresh();
  const c = {slug, letter, version}; if (!versionOf(c)) return false;
  if (!same(c, Z.cur)) { pause(); seq++; drop(coming); drop(deck); coming = deck = null; Object.assign(Z, {cur: c, cmp: null, busy: false, at: 0, dur: 0}); prepare(); }
  Z.q = ''; Z.filter = 'all'; arrange(); draw(); loadNotes(); reveal(); emit(true);
  return true;
}
function unmount() { if (Z.root) Z.root.remove(); Z.el = null; }
function mountBar(el) {
  style();
  if (!Z.bar) { Z.bar = document.createElement('div'); Z.bar.className = 'ls-bar'; Z.bar.setAttribute('role', 'region'); Z.bar.setAttribute('aria-label', 'Player'); listen(Z.bar); if (sizes) sizes.observe(Z.bar); }
  if (Z.bar.parentNode !== el) el.appendChild(Z.bar);
  fit(Z.bar); draw(); if (!Z.loaded) refresh();
}
document.addEventListener('listening:jobs', e => {                    // an order that got done while something else was on the screen
  const was = Z.known; Z.known = {}; e.detail.jobs.forEach(j => { Z.known[j.id] = j.status; });
  if (!was) return;
  const j = e.detail.jobs.find(x => was[x.id] && was[x.id] !== x.status && !isOpen(x)); if (!j) return;
  if (j.status === 'done') say(j.song + ': your new version is ready.', '', ['Play new v' + j.resultVersion, () => playResult(j)]);
  else say(j.song + ': ' + (j.error || 'the order could not be done.'), 'bad');
});

window.Listening = {mount, unmount, mountBar, choose, now, playing: () => Z.playing, play, pause, openSendJob, refresh, addSong, orders,
  playOrder: id => { const j = Z.jobs.find(x => x.id === id); return j ? playResult(j) : false; }, hideOrder: hide};
})();
