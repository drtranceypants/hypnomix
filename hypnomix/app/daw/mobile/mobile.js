/**
 * HypnoDAW Mobile Companion PWA Controller
 * Supports both Cloudflare hypnomix-collab rooms and HypnoDAW desktop LAN bridge sessions.
 * 4 focused mobile workflows:
 *   1. Record Overdub (24-bit WAV + count-in + latency nudge + IndexedDB offline queue)
 *   2. Stem Practice Mixer (Mute / Solo / Volume / A-B Bar Loop)
 *   3. Time Travel & Comments (Snapshots + Timestamped Text/Voice Notes)
 *   4. How a take feels ("Keep My Feel" / "Too Robotic" / "Love It")
 */
import { CollabAudioEngine } from './js/audio-engine.js';
import { SessionApi, clientIdentity, newId, saveWav } from './js/collab-api.js';
import { OfflineTakeQueue } from './js/offline-queue.js';
import { concatChannelChunks, encodeWav24 } from './js/wav-encoder.js';

const STEM_COLORS = ['#f5a623', '#5ef2d6', '#7b8cff', '#ff6b9d', '#7bf1a8', '#4dd2ff'];
const PRESENCE_EVERY_MS = 25_000;
const VOICE_NOTE_MAX_SEC = 90;
const offlineQueue = new OfflineTakeQueue();

function detectMobileDevice() {
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent || '' : '';
  if (/iPhone|iPad|iPod/i.test(ua)) return 'ios';
  if (/Android/i.test(ua)) return 'android';
  return 'mobile';
}

// --- Light, Dark or Auto ---
// First, so the page is painted in the right colours from the start
const THEME_KEY = 'hypnodaw-mobile-theme';
const THEMES = ['auto', 'light', 'dark'];
const THEME_NAMES = { auto: 'Auto', light: 'Light', dark: 'Dark' };
const THEME_BAR = { light: '#f5f1ea', dark: '#0f1217' }; // the browser's own bar: --m-bg in mobile.css
const THEME_ICON = {
  auto: 'M12 3.5a8.5 8.5 0 0 0 0 17z',
  light: 'M12 3.5a8.5 8.5 0 0 1 0 17 8.5 8.5 0 0 1 0-17z',
  dark: 'M8 4.6a8.5 8.5 0 1 0 11.4 11.4A8 8 0 0 1 8 4.6z',
};
const prefersLight = window.matchMedia('(prefers-color-scheme: light)');
let theme = 'auto';
try {
  const saved = localStorage.getItem(THEME_KEY);
  if (THEMES.includes(saved)) theme = saved;
} catch { /* private browsing: Auto, and the choice lasts until the page is closed */ }

function applyTheme() {
  const root = document.documentElement;
  if (theme === 'auto') delete root.dataset.theme;
  else root.dataset.theme = theme;
  for (const bar of document.querySelectorAll('meta[name="theme-color"]')) {
    const system = bar.media.includes('light') ? 'light' : 'dark';
    bar.content = THEME_BAR[theme === 'auto' ? system : theme];
  }
  const next = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
  const button = document.getElementById('mBtnTheme');
  const what = theme === 'auto' ? 'Auto (matches this phone)' : THEME_NAMES[theme];
  button.setAttribute('aria-label', `Colours: ${what}. Tap for ${THEME_NAMES[next]}`);
  button.querySelector('.m-theme-full').setAttribute('d', THEME_ICON[theme]);
  document.getElementById('mThemeLabel').textContent = THEME_NAMES[theme];
}
applyTheme();

document.getElementById('mBtnTheme').addEventListener('click', () => {
  theme = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch { /* private browsing */ }
  applyTheme();
  ring.recolour();
  showToast(theme === 'auto' ? 'Colours match this phone' : `${THEME_NAMES[theme]} colours`, 1500);
});
prefersLight.addEventListener?.('change', () => ring.recolour()); // iOS 13 has no addEventListener here

const params = new URLSearchParams(window.location.search);
const isLanBridge = params.get('mode') === 'lan';
const api = new SessionApi({
  prefix: isLanBridge ? '/api/daw/collab/sessions' : '/api/sessions',
  client: clientIdentity('mob', () => localStorage),
});
// Browsers only give the microphone to secure (https) pages, so not to the studio's own Wi-Fi address
const canUseMic = window.isSecureContext && Boolean(navigator.mediaDevices?.getUserMedia);

if (params.has('passcode')) {
  // A passcode in the address ends up in the browser history. Take it out; it is typed in instead.
  params.delete('passcode');
  window.history.replaceState(null, '', `${window.location.pathname}?${params}${window.location.hash}`);
}

const state = {
  sessionId: params.get('session') || '',
  device: detectMobileDevice(),
  session: null,
  tracks: [],
  stemProblems: new Map(), // stem id -> { name, why }
  takes: [], // { id, trackName, performerName, durationSec, status, error, isPersistent, serverId, wavBuffer }
  peers: [],
  comments: [],
  markers: [],
  snapshots: [],
  loopEnabled: false,
  loopStartBar: 1,
  loopEndBar: 9,
  voice: null,
  pollTimer: null,
  loadId: 0,
};
api.sessionId = state.sessionId;

const el = {
  title: document.getElementById('mSessionTitle'),
  meta: document.getElementById('mSessionMeta'),
  infoBpm: document.getElementById('mInfoBpm'),
  infoKey: document.getElementById('mInfoKey'),
  infoSig: document.getElementById('mInfoSig'),
  connBadge: document.getElementById('mConnBadge'),
  queueBadge: document.getElementById('mQueueBadge'),
  presenceRow: document.getElementById('mPresenceRow'),
  btnRewind: document.getElementById('mBtnRewind'),
  btnPlay: document.getElementById('mBtnPlay'),
  btnClick: document.getElementById('mBtnClick'),
  clock: document.getElementById('mClock'),
  bar: document.getElementById('mBar'),
  performer: document.getElementById('mPerformer'),
  noteName: document.getElementById('mNoteName'),
  trackName: document.getElementById('mTrackName'),
  btnRecord: document.getElementById('mBtnRecord'),
  recLabel: document.getElementById('mRecLabel'),
  recRing: document.getElementById('mRecRing'),
  meterDb: document.getElementById('mMeterDb'),
  meterFill: document.getElementById('mMeterFill'),
  countIn: document.getElementById('mCountIn'),
  inputMode: document.getElementById('mInputMode'),
  latencySlider: document.getElementById('mLatencySlider'),
  latencyLabel: document.getElementById('mLatencyLabel'),
  btnArm: document.getElementById('mBtnArm'),
  monitorToggle: document.getElementById('mMonitorToggle'),
  btnSyncQueue: document.getElementById('mBtnSyncQueue'),
  takesList: document.getElementById('mTakesList'),
  btnLoopToggle: document.getElementById('mBtnLoopToggle'),
  loopStartBar: document.getElementById('mLoopStartBar'),
  loopEndBar: document.getElementById('mLoopEndBar'),
  mixerMarkers: document.getElementById('mMixerMarkers'),
  localStemFile: document.getElementById('mLocalStemFile'),
  stemsList: document.getElementById('mStemsList'),
  snapshotsList: document.getElementById('mSnapshotsList'),
  snapshotsCard: document.getElementById('mSnapshotsCard'),
  hostNote: document.getElementById('mHostNote'),
  hostNoteText: document.getElementById('mHostNoteText'),
  noteTimeTag: document.getElementById('mNoteTimeTag'),
  noteForm: document.getElementById('mNoteForm'),
  noteInput: document.getElementById('mNoteInput'),
  btnVoiceNote: document.getElementById('mBtnVoiceNote'),
  commentsList: document.getElementById('mCommentsList'),
  feedbackTake: document.getElementById('mFeedbackTake'),
  feedbackNote: document.getElementById('mFeedbackNote'),
  feedbackCount: document.getElementById('mFeedbackCount'),
  feedbackList: document.getElementById('mFeedbackList'),
  passcodeModal: document.getElementById('mPasscodeModal'),
  passcodeForm: document.getElementById('mPasscodeForm'),
  passcodeInput: document.getElementById('mPasscodeInput'),
  passcodeError: document.getElementById('mPasscodeError'),
  micNotice: document.getElementById('mMicNotice'),
  toast: document.getElementById('mToast'),
};

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function showToast(msg, ms = 3000) {
  el.toast.textContent = msg;
  el.toast.classList.remove('hidden');
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.toast.classList.add('hidden'), ms);
}

/** Write only what changed: the clock and the meter call this many times a second. */
function setText(node, text) {
  if (node.textContent !== text) node.textContent = text;
}

function fmtTime(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  const rem = (s % 60).toFixed(1).padStart(4, '0');
  return `${String(m).padStart(2, '0')}:${rem}`;
}

function fmtBar(sec) {
  const beatSec = 60 / (engine.bpm || 120);
  const totalBeats = Math.max(0, sec) / beatSec;
  const bar = Math.floor(totalBeats / (engine.timeSigNum || 4)) + 1;
  const beat = Math.floor(totalBeats % (engine.timeSigNum || 4)) + 1;
  return `${bar}.${beat}`;
}

function barToSec(barNum) {
  const b = Math.max(1, Number(barNum) || 1);
  return (b - 1) * (60 / (engine.bpm || 120)) * (engine.timeSigNum || 4);
}

/**
 * The ring around the record button. It swells with the microphone level, with a slow uneven edge so it moves
 * like breath rather than like a machine. It draws only while there is something to show, and with "reduce
 * motion" on it is a plain circle that only follows the level.
 */
function createLevelRing(canvas) {
  const SIZE = 228;
  const REST = 88; // just outside the button
  const POINTS = 72;
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)');
  const g = canvas.getContext('2d');
  let colours = null;
  let target = 0;
  let level = 0;
  let hot = 0;
  let frame = 0;
  let last = 0;
  let t = 0;

  function readColours() {
    const css = getComputedStyle(document.documentElement);
    const of = (name) => css.getPropertyValue(name).trim();
    colours = { idle: of('--m-line-hi'), on: of('--m-cyan-line'), rec: of('--m-rec'), hot: of('--m-acc') };
  }

  /** One closed, wavy circle. `lift` is how far the level pushes it out. */
  function trace(lift, wobble, phase) {
    g.beginPath();
    for (let i = 0; i <= POINTS; i += 1) {
      const a = (i / POINTS) * Math.PI * 2;
      const wave = Math.sin(a * 3 + t * 1.3 + phase) * 0.5 + Math.sin(a * 5 - t * 1.9) * 0.3 + Math.sin(a * 2 + t * 0.7 - phase) * 0.2;
      const r = REST + lift + wave * wobble;
      const x = SIZE / 2 + Math.cos(a) * r;
      const y = SIZE / 2 + Math.sin(a) * r;
      if (i === 0) g.moveTo(x, y);
      else g.lineTo(x, y);
    }
    g.closePath();
  }

  function draw() {
    if (!colours) readColours();
    const scale = Math.min(3, window.devicePixelRatio || 1);
    if (canvas.width !== Math.round(SIZE * scale)) canvas.width = canvas.height = Math.round(SIZE * scale);
    g.setTransform(scale, 0, 0, scale, 0, 0);
    g.clearRect(0, 0, SIZE, SIZE);
    const live = engine.isRecording || engine.isCountingIn;
    const colour = hot > 0 ? colours.hot : live ? colours.rec : level > 0.01 ? colours.on : colours.idle;
    const still = calm.matches;
    const breath = live && !still ? 1.2 + Math.sin(t * 2.2) * 1.2 : 0;
    const wobble = still ? 0 : level * 7 + breath * 0.5;
    g.strokeStyle = colour;
    g.fillStyle = colour;
    if (level > 0.01) {
      g.globalAlpha = 0.2;
      trace(level * 17 + breath, wobble, 1.6); // the soft outer edge; the button covers the middle
      g.fill();
    }
    g.globalAlpha = 1;
    g.lineWidth = 2 + level * 3;
    trace(level * 10 + breath, wobble * 0.7, 0);
    g.stroke();
  }

  function step(now) {
    frame = 0;
    const dt = Math.min(0.05, (now - last) / 1000 || 0.016);
    last = now;
    t += dt;
    hot = Math.max(0, hot - dt);
    // Quick to rise, slow to fall, the same at 60 and 120 frames a second
    level += (target - level) * (1 - Math.exp(-dt / (target > level ? 0.045 : 0.22)));
    if (target < 0.004 && level < 0.004) level = 0;
    draw();
    const live = engine.isRecording || engine.isCountingIn;
    if (live || hot > 0 || Math.abs(target - level) > 0.002 || level > 0.02) wake();
  }

  function wake() {
    if (frame) return;
    if (performance.now() - last > 200) last = performance.now();
    frame = requestAnimationFrame(step);
  }

  return {
    wake,
    hear(next, peak) {
      target = next;
      if (peak >= 0.98) hot = 0.6; // too loud: the ring turns amber for a moment
      if (Math.abs(target - level) > 0.004 || hot > 0) wake();
    },
    recolour() {
      colours = null;
      wake();
    },
  };
}

let meterTextAt = 0;
const engine = new CollabAudioEngine({
  onTimeUpdate: (sec) => {
    const time = fmtTime(sec);
    setText(el.clock, time);
    setText(el.bar, `Bar ${fmtBar(sec)}`);
    setText(el.noteTimeTag, `@ ${time}`);
  },
  onTransportChange: ({ isPlaying, isRecording }) => {
    el.btnPlay.classList.toggle('playing', isPlaying && !isRecording);
    el.btnPlay.textContent = isPlaying && !isRecording ? '⏸\ufe0e Pause' : '▶\ufe0e Play';
    el.btnRecord.classList.toggle('recording', isRecording);
    el.recLabel.textContent = isRecording ? 'TAP TO STOP' : 'TAP TO RECORD';
    ring.wake();
  },
  onCountIn: ({ beats }) => {
    showToast(`Count-in: ${beats} beats…`, 1800);
    ring.wake();
  },
  onMeter: (peak, rms) => {
    const level = Math.min(1, Math.max(0, Math.sqrt(rms) * 1.45));
    ring.hear(level, peak);
    el.meterFill.style.transform = `scaleX(${level.toFixed(3)})`;
    const now = performance.now();
    if (now - meterTextAt < 100) return; // ten times a second is as fast as anyone reads
    meterTextAt = now;
    const db = peak > 1e-5 ? 20 * Math.log10(peak) : -Infinity;
    setText(el.meterDb, Number.isFinite(db) ? `${db.toFixed(1)} dB` : '-∞ dB');
  },
  onInterrupted: () => {
    // A call, Siri, or the microphone was unplugged
    if (engine.isCountingIn) engine.stop();
    else finishTake('Recording stopped by an interruption. What you played is kept.').catch(showProblem);
  },
  onDisarmed: () => {
    el.btnArm.classList.remove('active');
    el.btnArm.textContent = 'Arm Mic';
    ring.hear(0, 0);
    el.meterFill.style.transform = 'scaleX(0)';
    setText(el.meterDb, '-∞ dB');
  },
});

const ring = createLevelRing(el.recRing);
ring.wake();

function showProblem(err) {
  showToast(err?.message || 'Something went wrong.', 4500);
}

const performer = () => el.performer.value.trim() || 'Mobile Bandmate';

// The name is asked where one records and where one writes a note. It is one name, and this phone remembers it.
const NAME_KEY = 'hypnodaw-mobile-name';
function setPerformer(name, from) {
  for (const field of [el.performer, el.noteName]) if (field !== from) field.value = name;
}
try {
  setPerformer(localStorage.getItem(NAME_KEY) || '');
} catch {
  // private browsing: ask again next time
}
for (const field of [el.performer, el.noteName]) {
  field.addEventListener('input', () => setPerformer(field.value, field));
  field.addEventListener('change', () => {
    try {
      localStorage.setItem(NAME_KEY, field.value.trim());
    } catch {
      // the name still counts until the page is closed
    }
    syncPresenceAndComments(); // the others see the new name at once, not at the next round
  });
}
const barAt = (sec) => Math.max(1, parseInt(fmtBar(sec).split('.')[0], 10) || 1);

function updateConnBadge() {
  const online = navigator.onLine !== false;
  el.connBadge.classList.toggle('online', online);
  el.connBadge.classList.toggle('offline', !online);
  el.connBadge.textContent = !online
    ? 'Offline Mode'
    : state.sessionId
      ? (isLanBridge ? 'Studio Wi-Fi' : 'Live Sync')
      : 'Local Mode';
}

async function refreshQueueBadge() {
  const n = await offlineQueue.count(state.sessionId);
  el.queueBadge.classList.toggle('hidden', n === 0);
  el.queueBadge.textContent = `${n} waiting`;
}

// --- Tab Navigation ---
const countOf = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

function switchTab(name) {
  document.querySelectorAll('.m-tab').forEach((btn) => {
    const on = btn.dataset.tab === name;
    btn.classList.toggle('active', on);
    btn.setAttribute('aria-selected', String(on));
    btn.tabIndex = on ? 0 : -1;
  });
  document.querySelectorAll('.m-panel').forEach((panel) => {
    const on = panel.id === `panel-${name}`;
    panel.classList.toggle('active', on);
    panel.hidden = !on;
  });
  document.querySelector('.m-main').scrollTop = 0; // each tab opens at its top
}

document.querySelectorAll('.m-tab').forEach((btn) => {
  btn.addEventListener('click', () => switchTab(btn.dataset.tab));
});
document.querySelector('.m-tabbar').addEventListener('keydown', (e) => {
  const tabs = [...document.querySelectorAll('.m-tab')];
  const at = tabs.indexOf(document.activeElement);
  const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: tabs.length - 1 }[e.key];
  if (at < 0 || to === undefined) return;
  e.preventDefault();
  const tab = tabs[(to + tabs.length) % tabs.length];
  switchTab(tab.dataset.tab);
  tab.focus();
});

// --- Rendering ---
function renderPresence() {
  el.presenceRow.innerHTML = '';
  for (const p of state.peers.slice(0, 8)) {
    const chip = document.createElement('span');
    chip.className = 'm-peer-chip';
    const ico = p.state === 'recording' ? '●' : p.device === 'desktop' ? '🎛' : '📱';
    chip.innerHTML = `<i class="m-peer-dot" style="background:${escapeHtml(p.color || '#f5a623')}"></i>${ico} ${escapeHtml(p.name)}`;
    el.presenceRow.appendChild(chip);
  }
}

function renderStems() {
  if (!state.tracks.length && !state.stemProblems.size) {
    el.stemsList.innerHTML = '<p class="m-empty">Connect to a HypnoDAW share link or tap <strong>+ Add Audio</strong> to practice with stems.</p>';
    return;
  }
  el.stemsList.innerHTML = '';
  for (const meta of state.tracks) {
    const tr = engine.tracks.get(meta.id);
    if (!tr) continue;
    const row = document.createElement('div');
    row.className = 'm-stem-row';
    row.innerHTML = `
      <div class="m-stem-head">
        <div class="m-stem-name">
          <i class="m-stem-swatch" style="background:${escapeHtml(meta.color || '#5ef2d6')}"></i>
          <span>${escapeHtml(meta.name)}</span>
        </div>
        <div class="m-stem-btns">
          <button type="button" class="m-ms-btn btn-m ${tr.muted ? 'muted' : ''}" aria-pressed="${tr.muted}" aria-label="Mute ${escapeHtml(meta.name)}">M</button>
          <button type="button" class="m-ms-btn btn-s ${tr.solo ? 'soloed' : ''}" aria-pressed="${tr.solo}" aria-label="Solo ${escapeHtml(meta.name)}">S</button>
        </div>
      </div>
      <input class="m-stem-fader" type="range" min="0" max="1.4" step="0.02" value="${tr.gain}" aria-label="Volume for ${escapeHtml(meta.name)}" />
    `;
    const btnM = row.querySelector('.btn-m');
    const btnS = row.querySelector('.btn-s');
    const fader = row.querySelector('.m-stem-fader');
    btnM.addEventListener('click', () => {
      tr.muted = !tr.muted;
      engine.setTrackMix(meta.id, { muted: tr.muted });
      btnM.classList.toggle('muted', tr.muted);
      btnM.setAttribute('aria-pressed', String(tr.muted));
    });
    btnS.addEventListener('click', () => {
      tr.solo = !tr.solo;
      engine.setTrackMix(meta.id, { solo: tr.solo });
      btnS.classList.toggle('soloed', tr.solo);
      btnS.setAttribute('aria-pressed', String(tr.solo));
    });
    fader.addEventListener('input', () => engine.setTrackMix(meta.id, { gain: Number(fader.value) }));
    el.stemsList.appendChild(row);
  }
  if (state.stemProblems.size) {
    const card = document.createElement('div');
    card.className = 'm-item-card';
    const lines = [...state.stemProblems.values()].map((x) => `${escapeHtml(x.name)}: ${escapeHtml(x.why)}`);
    card.innerHTML = `
      <div class="m-item-body">${lines.join('<br>')}</div>
      <button type="button" class="m-chip-btn">Try again</button>
    `;
    card.querySelector('button').addEventListener('click', () => loadSession());
    el.stemsList.appendChild(card);
  }
}

function renderMixerMarkers() {
  el.mixerMarkers.innerHTML = '';
  for (const m of state.markers) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'm-chip-btn';
    btn.textContent = `${m.label} (${fmtTime(m.timeSec || 0)})`;
    btn.addEventListener('click', () => {
      engine.seek(m.timeSec || 0);
      showToast(`Jumped to ${m.label}`);
    });
    el.mixerMarkers.appendChild(btn);
  }
}

const TAKE_STATUS = {
  local: 'On this phone',
  sending: 'Sending…',
  queued: '⏳ Waiting to send',
  sent: '✓ Sent',
  failed: 'Not sent',
};

function renderTakes() {
  if (!state.takes.length) {
    el.takesList.innerHTML = '<p class="m-empty">No takes yet. Tap the round button to record. Takes recorded without a connection are kept and sent when it is back.</p>';
  } else {
    el.takesList.innerHTML = '';
    for (const t of state.takes) {
      const card = document.createElement('div');
      card.className = 'm-item-card';
      const kept = t.status !== 'sent' && t.status !== 'local';
      const note = kept && t.isPersistent === false
        ? 'This browser won’t store it. Keep this page open until it is sent, or save the file.'
        : t.status === 'failed' || t.status === 'queued' ? t.error : '';
      card.innerHTML = `
        <div class="m-item-top">
          <strong>${escapeHtml(t.trackName)} (${escapeHtml(t.performerName)})</strong>
          <span class="mono">${t.durationSec.toFixed(1)}s · ${TAKE_STATUS[t.status]}</span>
        </div>
        ${note ? `<div class="m-item-body">${escapeHtml(note)}</div>` : ''}
        ${t.status === 'sent' ? '' : `<div class="m-item-actions">
          ${t.status === 'failed' ? '<button type="button" class="m-chip-btn btn-retry">Try again</button>' : ''}
          <button type="button" class="m-chip-btn btn-save">Save WAV</button>
        </div>`}
      `;
      card.querySelector('.btn-retry')?.addEventListener('click', async () => {
        await offlineQueue.retry(t.id);
        t.status = 'queued';
        t.error = '';
        renderTakes();
        await flushQueue({ force: true });
      });
      card.querySelector('.btn-save')?.addEventListener('click', async () => {
        const wav = t.wavBuffer || (await offlineQueue.get(t.id))?.wavBytes;
        if (wav) saveWav(wav, `${t.trackName}_${t.performerName}_${Math.round(engine.bpm)}bpm`);
        else showToast('This take is no longer on this phone.');
      });
      el.takesList.appendChild(card);
    }
  }
  // Update AI feedback take picker
  const prev = el.feedbackTake.value;
  el.feedbackTake.innerHTML = '<option value="">Current Playhead / Active Mix</option>';
  const mine = new Set(state.takes.map((t) => t.serverId).filter(Boolean));
  for (const t of state.takes) {
    const opt = document.createElement('option');
    opt.value = t.serverId || t.id;
    opt.textContent = `${t.trackName} — ${t.performerName}`;
    el.feedbackTake.appendChild(opt);
  }
  if (state.session?.takes) {
    for (const t of state.session.takes) {
      if (mine.has(t.id)) continue;
      const opt = document.createElement('option');
      opt.value = t.id;
      opt.textContent = `${t.trackName} (${t.performerName})`;
      el.feedbackTake.appendChild(opt);
    }
  }
  if (prev) el.feedbackTake.value = prev;
}

function renderSnapshots() {
  const snaps = state.snapshots;
  el.snapshotsCard.classList.toggle('hidden', !snaps.length); // nothing to compare: no card
  el.snapshotsList.innerHTML = '';
  for (const s of snaps) {
    const card = document.createElement('div');
    card.className = 'm-item-card';
    card.innerHTML = `
      <div class="m-item-top">
        <strong>${escapeHtml(s.name)}</strong>
        <span class="mono">${Math.round(s.bpm || engine.bpm)} BPM</span>
      </div>
      <div class="m-item-body">${escapeHtml(s.note || 'Tap to audition from Bar 1')}</div>
      <button type="button" class="m-chip-btn btn-audition">▶ Audition Snapshot</button>
    `;
    card.querySelector('.btn-audition').addEventListener('click', () => {
      engine.seek(0);
      engine.play(0);
      showToast(`Auditioning "${s.name}"`);
    });
    el.snapshotsList.appendChild(card);
  }
}

function renderCommentsAndFeedback() {
  const notes = state.comments.filter((c) => c.kind !== 'ai-feedback');
  const ratings = state.comments.filter((c) => c.kind === 'ai-feedback');

  if (!notes.length) {
    el.commentsList.innerHTML = '<p class="m-empty">No notes yet. Drop feedback at any moment in the song.</p>';
  } else {
    el.commentsList.innerHTML = '';
    for (const c of notes) {
      const card = document.createElement('div');
      card.className = 'm-item-card';
      const ico = c.kind === 'voice-note' ? '🎙 ' : '';
      card.innerHTML = `
        <div class="m-item-top">
          <strong>${ico}${escapeHtml(c.author || 'Bandmate')}</strong>
          <button type="button" class="m-link-btn btn-jump mono">${fmtTime(c.timeSec || 0)}</button>
        </div>
        <div class="m-item-body">${escapeHtml(c.text)}</div>
        ${c.audioUrl ? '<button type="button" class="m-chip-btn btn-listen">▶ Listen</button>' : ''}
      `;
      card.querySelector('.btn-jump').addEventListener('click', () => engine.seek(c.timeSec || 0));
      card.querySelector('.btn-listen')?.addEventListener('click', () => playVoiceNote(c.audioUrl));
      el.commentsList.appendChild(card);
    }
  }

  el.feedbackCount.textContent = `${ratings.length} rating${ratings.length === 1 ? '' : 's'}`;
  // Without a session nothing leaves this device, and the page says so
  const local = !state.sessionId;
  const heading = el.feedbackList.closest('.m-card')?.querySelector('h2');
  if (heading) heading.textContent = local ? 'Local Feel Notes (Device Only)' : 'Synced Feel History';
  const labelMap = { 'keep-my-feel': '🫶 Keep My Feel', 'too-robotic': '🤖 Too Robotic', 'love-it': '✨ Love It' };
  if (!ratings.length) {
    el.feedbackList.innerHTML = local
      ? '<p class="m-empty">Tap one of the three above to keep a rating on this device. Join a session to share your ratings with the studio.</p>'
      : '<p class="m-empty">No ratings yet. Tap one of the three above to send it to the studio.</p>';
  } else {
    el.feedbackList.innerHTML = '';
    for (const r of ratings) {
      const card = document.createElement('div');
      card.className = 'm-item-card';
      card.innerHTML = `
        <div class="m-item-top">
          <strong>${escapeHtml(labelMap[r.rating] || r.rating)}</strong>
          <span class="mono">${fmtTime(r.timeSec || 0)} · ${escapeHtml(r.author || 'Bandmate')}</span>
        </div>
        <div class="m-item-body">${escapeHtml(r.text)}</div>
      `;
      el.feedbackList.appendChild(card);
    }
  }
}

// --- Notes kept on this device while no session is open ---
const LOCAL_NOTES_KEY = 'hypnodaw-mobile-local-notes';
const LOCAL_NOTES_MAX = 200;

function loadLocalNotes() {
  try {
    const saved = JSON.parse(localStorage.getItem(LOCAL_NOTES_KEY) || '[]');
    return Array.isArray(saved) ? saved.filter((n) => n && typeof n === 'object' && n.kind) : [];
  } catch {
    return [];
  }
}

/** True when the notes are really stored: private browsing or a full phone may refuse. */
function saveLocalNotes() {
  try {
    const keep = state.comments.filter((n) => n.kind !== 'voice-note').slice(0, LOCAL_NOTES_MAX);
    localStorage.setItem(LOCAL_NOTES_KEY, JSON.stringify(keep));
    return true;
  } catch {
    return false;
  }
}

// --- Network & Sync ---
/** Post now, or keep it and send it later. Says which. */
async function sendNote(payload, { done, wavBuffer = null }) {
  payload.idempotencyKey = newId('note');
  if (!state.sessionId) {
    state.comments.unshift({ ...payload, id: payload.idempotencyKey, createdAt: new Date().toISOString() });
    renderCommentsAndFeedback();
    const saved = saveLocalNotes();
    if (wavBuffer) showToast('Open a session link to send voice notes.');
    else if (saved) showToast('Saved locally on this device (join a session to sync)', 3500);
    else showToast('Kept until you close this page (join a session to sync)', 3500);
    return;
  }
  try {
    noteSent(await api.postNote(payload, wavBuffer));
    showToast(done);
  } catch (err) {
    const entry = await offlineQueue.enqueueComment({ sessionId: state.sessionId, payload, wavBuffer });
    await refreshQueueBadge();
    if (err.locked) askPasscode(err);
    else if (err.offline && entry.isPersistent) showToast('No connection. Kept on this phone and sent when it is back.');
    else if (err.offline) showToast('No connection. Keep this page open until it is sent.', 5000);
    else await flushQueue({ force: true }); // settles whether the server's answer was final
  }
}

function noteSent(data) {
  if (Array.isArray(data.comments)) state.comments = data.comments;
  if (Array.isArray(data.markers)) state.markers = data.markers;
  renderCommentsAndFeedback();
  renderMixerMarkers();
}

async function syncPresenceAndComments() {
  if (!state.sessionId || document.visibilityState === 'hidden') return;
  try {
    const here = await api.presence({
      name: performer(),
      role: 'mobile',
      device: state.device,
      state: engine.isRecording ? 'recording' : engine.isPlaying ? 'listening' : 'idle',
      playheadSec: engine.currentTimeSec,
    });
    state.peers = here.peers || [];
    if (Array.isArray(here.markers)) state.markers = here.markers;
    renderPresence();
    renderMixerMarkers();
    noteSent(await api.comments());
  } catch (err) {
    if (err.locked) askPasscode(err);
    // Otherwise there is no connection: the next one in 25 seconds will do
  }
}

function startPresence() {
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(syncPresenceAndComments, PRESENCE_EVERY_MS);
  return syncPresenceAndComments();
}

function showPasscode(open) {
  el.passcodeModal.classList.toggle('hidden', !open);
  // Nothing behind the question can be tapped or reached with a keyboard
  for (const part of document.querySelectorAll('.m-header, .m-main, .m-tabbar')) part.inert = open;
}

function askPasscode(err) {
  clearInterval(state.pollTimer);
  el.passcodeError.textContent = api.passcode ? 'Incorrect passcode. Check it with the person who sent the link.' : '';
  if (err.status === 429) el.passcodeError.textContent = err.message;
  if (!el.passcodeModal.classList.contains('hidden')) return;
  showPasscode(true);
  el.passcodeInput.focus();
}

/** Tempo, key and time signature of the song. A key the session does not give is never guessed. */
function renderInfoPill(s) {
  const key = typeof s.key === 'string' ? s.key.trim().slice(0, 24) : '';
  setText(el.infoBpm, `${Math.round((Number(s.bpm) || 120) * 10) / 10} BPM`);
  setText(el.infoKey, key || 'Key not set');
  setText(el.infoSig, `${s.timeSigNum || 4}/${s.timeSigDen || 4}`);
}

/**
 * Open the session, or catch up after the connection was gone. Nothing here needs sound, so nothing waits for
 * the first tap. Tracks already loaded stay, and playing or recording carries on.
 */
async function loadSession() {
  if (!state.sessionId) return;
  state.loadId += 1;
  const { loadId } = state;
  const isOld = () => loadId !== state.loadId; // a newer load has taken over
  updateConnBadge();
  await restoreTakes();
  let s;
  try {
    const data = await api.session();
    s = data.session || data;
  } catch (err) {
    if (isOld()) return;
    const waitingForCode = !el.passcodeModal.classList.contains('hidden');
    if (err.locked || (err.status === 429 && waitingForCode)) askPasscode(err);
    else if (err.offline) {
      if (waitingForCode) el.passcodeError.textContent = 'No connection. Try again in a moment.';
      showToast('No connection. You can still record: takes are kept and sent later.', 4500);
    } else showToast(err.message, 4500);
    return;
  }
  if (isOld()) return;
  showPasscode(false);
  el.passcodeInput.value = '';
  const firstTime = !state.session;
  state.session = s;
  el.title.textContent = s.title || 'HypnoDAW Studio';
  el.meta.textContent = countOf((s.stems || []).length, 'stem');
  renderInfoPill(s);
  const words = typeof s.hostNote === 'string' ? s.hostNote.trim() : '';
  setText(el.hostNoteText, words);
  el.hostNote.classList.toggle('hidden', !words);
  if (!engine.isPlaying && !engine.isCountingIn) {
    engine.setTransportConfig({ bpm: s.bpm || 120, timeSigNum: s.timeSigNum || 4, timeSigDen: s.timeSigDen || 4 });
    applyLoop();
  }
  if (firstTime) {
    engine.setTransportConfig({ countInBars: s.countInBars ?? 1 });
    el.countIn.value = String(s.countInBars ?? 1);
  }
  state.markers = Array.isArray(s.markers) ? s.markers : [];
  state.snapshots = Array.isArray(s.snapshots) ? s.snapshots : [];
  renderMixerMarkers();
  renderSnapshots();
  renderTakes();
  startPresence();
  flushQueue().catch(showProblem);
  await loadStems(s.stems || [], isOld);
}

async function loadStems(stems, isOld) {
  const missing = stems.filter((x) => x.audioUrl && !engine.tracks.has(x.id));
  state.stemProblems.clear();
  for (const [i, stem] of missing.entries()) {
    showToast(`Loading track ${i + 1} of ${missing.length}…`, 60_000);
    try {
      const arrayBuffer = await api.audio(stem.audioUrl);
      if (isOld()) return;
      await engine.loadTrackFromArrayBuffer({ id: stem.id, kind: 'stem', arrayBuffer }).catch(() => {
        throw new Error('this phone can’t play this kind of file');
      });
      if (isOld()) {
        engine.removeTrack(stem.id); // the newer load fetches it itself
        return;
      }
      const color = stem.color || STEM_COLORS[stems.indexOf(stem) % STEM_COLORS.length];
      state.tracks.push({ id: stem.id, name: stem.name, color });
    } catch (err) {
      if (isOld()) return;
      state.stemProblems.set(stem.id, { name: stem.name, why: err.offline ? 'no connection' : err.message });
    }
    renderStems();
  }
  renderStems();
  if (state.stemProblems.size) showToast('Some tracks could not be loaded. See the Mixer.', 4500);
  else if (missing.length) showToast('Ready to play.');
}

/** Takes from an earlier visit that never reached the session. */
async function restoreTakes() {
  for (const item of await offlineQueue.summaries(state.sessionId)) {
    if (item.kind !== 'take' || state.takes.some((t) => t.id === item.id)) continue;
    state.takes.push({
      id: item.id,
      trackName: item.trackName,
      performerName: item.performerName,
      durationSec: item.durationSec,
      isPersistent: item.isPersistent !== false,
      status: item.status === 'queued' ? 'queued' : 'failed',
      error: item.lastError,
    });
  }
  renderTakes();
  await refreshQueueBadge();
}

/** Send what is waiting. Only what the server really accepted is marked as sent. */
async function flushQueue({ force = false } = {}) {
  if (!state.sessionId) return null;
  const refused = [];
  const res = await offlineQueue.flush({
    sessionId: state.sessionId,
    force,
    uploadTake: (item) => {
      const take = state.takes.find((t) => t.id === item.id);
      if (take) take.status = 'sending';
      renderTakes();
      return api.uploadTake(item);
    },
    postComment: (item) => api.postNote(item.payload, item.wavBuffer),
    onProgress: ({ status, item, reply, error }) => {
      if (item.kind === 'comment') {
        if (status === 'uploaded') noteSent(reply);
        else if (status === 'failed_permanent') refused.push(error);
        return;
      }
      if (status === 'uploaded' && reply.session) state.session = reply.session;
      const take = state.takes.find((t) => t.id === item.id);
      if (take) {
        take.status = { uploaded: 'sent', failed: 'queued', failed_permanent: 'failed' }[status];
        take.error = error || '';
        take.isPersistent = item.isPersistent;
        if (status === 'uploaded') {
          take.serverId = reply.take?.id;
          take.wavBuffer = null; // the session has it: free the memory
        }
      }
      if (status === 'failed_permanent') refused.push(error);
      renderTakes();
    },
  });
  await refreshQueueBadge();
  if (res.needsPasscode) askPasscode({ status: 403 });
  else if (refused.length) showToast(`Not accepted: ${refused[0]}`, 5000);
  return res;
}

async function playVoiceNote(audioUrl) {
  playVoiceNote.stop?.();
  try {
    await engine.unlock(); // first, while this still counts as the tap
    const buffer = await engine.ctx.decodeAudioData(await api.audio(audioUrl));
    const source = engine.ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(engine.ctx.destination);
    source.start();
    playVoiceNote.stop = () => source.stop(); // harmless once it has ended
  } catch (err) {
    showToast(err.offline ? 'No connection. The voice note could not be loaded.' : err.message || 'The voice note could not be played.');
  }
}

// --- Event Wiring ---
el.btnRewind.addEventListener('click', () => engine.seek(state.loopEnabled ? barToSec(state.loopStartBar) : 0));
el.btnPlay.addEventListener('click', async () => {
  if (engine.isPlaying && !engine.isRecording) engine.stop();
  else if (!engine.isRecording && !engine.isCountingIn) await engine.play(engine.currentTimeSec).catch(showProblem);
});
function setClick(on) {
  engine.clickEnabled = on;
  el.btnClick.classList.toggle('active', on);
  el.btnClick.setAttribute('aria-pressed', String(on));
}
el.btnClick.addEventListener('click', () => setClick(!engine.clickEnabled));

function micProblem(err) {
  if (err.name === 'NotAllowedError') return 'Allow the microphone for this page, then tap again.';
  if (err.name === 'NotFoundError') return 'No microphone was found.';
  return err.message || 'The microphone could not be used.';
}

el.btnArm.addEventListener('click', async () => {
  try {
    const info = await engine.armInput({ inputMode: el.inputMode.value });
    el.btnArm.classList.add('active');
    el.btnArm.textContent = `Armed (${info.estimatedLatencyMs}ms)`;
    showToast(`Mic armed at ${info.sampleRate} Hz (24-bit WAV)`);
  } catch (err) {
    showToast(micProblem(err), 4500);
  }
});

el.inputMode.addEventListener('change', () => engine.setInputMode(el.inputMode.value));
el.countIn.addEventListener('change', () => engine.setTransportConfig({ countInBars: Number(el.countIn.value) }));
el.monitorToggle.addEventListener('change', () => engine.setMonitorEnabled(el.monitorToggle.checked));
el.latencySlider.addEventListener('input', () => {
  engine.userCalibrationMs = Number(el.latencySlider.value);
  el.latencyLabel.textContent = `${engine.userCalibrationMs} ms`;
});

let finishing = false;

/** End the recording and keep the take: saved on the phone first, then sent. */
async function finishTake(message = '') {
  if (finishing) return;
  finishing = true;
  try {
    const res = engine.stopRecording();
    if (!res || res.durationSec < 0.1) return;
    const take = {
      ...res,
      id: newId('mtake'),
      performerName: el.performer.value.trim() || 'Mobile',
      trackName: el.trackName.value.trim() || 'Overdub',
      status: state.sessionId ? 'queued' : 'local',
      error: '',
    };
    state.takes.unshift(take);
    if (state.sessionId) {
      const entry = await offlineQueue.enqueueTake({ ...take, sessionId: state.sessionId });
      take.isPersistent = entry.isPersistent;
      await refreshQueueBadge();
    }
    renderTakes();
    showToast(message || `Captured ${res.durationSec.toFixed(1)}s.`);
    try {
      await engine.loadTrackFromArrayBuffer({ id: take.id, kind: 'take', arrayBuffer: res.wavBuffer, startSec: 0 });
      state.tracks.push({ id: take.id, name: `${take.trackName} (${take.performerName})`, color: '#ff4d6d' });
      renderStems();
    } catch {
      showToast('The take is kept, but this phone could not load it for playback.', 4500);
    }
  } finally {
    finishing = false;
  }
  if (!state.sessionId) return;
  const sent = await flushQueue();
  if (sent?.uploaded) showToast('Take sent to the session.');
  else if (sent?.remaining && !sent.needsPasscode) showToast('The take is kept here and will be sent later.', 4000);
}

el.btnRecord.addEventListener('click', async () => {
  try {
    if (engine.isRecording || engine.isCountingIn) await finishTake();
    else if (!finishing) await engine.startRecording(engine.currentTimeSec); // ignores a second tap by itself
  } catch (err) {
    showToast(micProblem(err), 4500);
  }
});

el.btnSyncQueue.addEventListener('click', async () => {
  if (!state.sessionId) return showToast('Open a session link to send your takes.');
  try {
    const res = await flushQueue({ force: true });
    if (res.uploaded) showToast(`Sent ${res.uploaded}.`);
    else if (!res.failed) showToast('Nothing is waiting.');
    else if (res.remaining && !res.needsPasscode) showToast('Could not send yet. It stays here and is tried again.');
  } catch (err) {
    showProblem(err);
  }
  return undefined;
});

/** The engine does the looping, so the click and the tracks go back together. */
function applyLoop() {
  engine.setLoop({
    enabled: state.loopEnabled,
    startSec: barToSec(state.loopStartBar),
    endSec: barToSec(state.loopEndBar),
  });
}

el.btnLoopToggle.addEventListener('click', () => {
  state.loopEnabled = !state.loopEnabled;
  el.btnLoopToggle.classList.toggle('active', state.loopEnabled);
  el.btnLoopToggle.setAttribute('aria-pressed', String(state.loopEnabled));
  el.btnLoopToggle.textContent = `Loop: ${state.loopEnabled ? 'ON' : 'OFF'}`;
  applyLoop();
});
function readLoopBars() {
  state.loopStartBar = Math.max(1, Math.round(Number(el.loopStartBar.value)) || 1);
  state.loopEndBar = Math.max(state.loopStartBar + 1, Math.round(Number(el.loopEndBar.value)) || state.loopStartBar + 8);
  el.loopStartBar.value = state.loopStartBar;
  el.loopEndBar.value = state.loopEndBar;
  applyLoop();
}
el.loopStartBar.addEventListener('change', readLoopBars);
el.loopEndBar.addEventListener('change', readLoopBars);

el.localStemFile.addEventListener('change', async () => {
  const files = Array.from(el.localStemFile.files || []);
  const unreadable = [];
  for (const f of files) {
    const id = newId('loc');
    try {
      await engine.loadTrackFromArrayBuffer({ id, kind: 'stem', arrayBuffer: await f.arrayBuffer() });
    } catch {
      unreadable.push(f.name);
      continue;
    }
    state.tracks.push({ id, name: f.name.replace(/\.[^.]+$/, ''), color: STEM_COLORS[state.tracks.length % STEM_COLORS.length] });
  }
  renderStems();
  el.localStemFile.value = ''; // so the same file can be picked again
  if (unreadable.length) showToast(`This phone can’t play ${unreadable.join(', ')}.`, 4500);
  else if (files.length) showToast(`Loaded ${files.length} stem(s) for practice.`);
});

el.noteForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const text = el.noteInput.value.trim();
  if (!text) return;
  el.noteInput.value = '';
  const timeSec = engine.currentTimeSec;
  await sendNote(
    { kind: 'comment', author: performer(), text, timeSec, bar: barAt(timeSec) },
    { done: 'Pinned note to timeline.' }
  ).catch(showProblem);
});

/** Any recording the browser can read -> a small 16 kHz mono WAV: plenty for speech, and every phone plays it. */
async function toVoiceWav(blob) {
  const audio = await engine.ensureContext().decodeAudioData(await blob.arrayBuffer());
  const rate = 16000;
  const frames = Math.ceil(Math.min(audio.duration, VOICE_NOTE_MAX_SEC) * rate);
  const offline = new OfflineAudioContext(1, frames, rate);
  const source = offline.createBufferSource();
  source.buffer = audio;
  source.connect(offline.destination);
  source.start();
  const mono = (await offline.startRendering()).getChannelData(0);
  return { wavBuffer: encodeWav24(concatChannelChunks([[mono]], 1), rate), durationSec: frames / rate };
}

async function recordVoiceNote() {
  const timeSec = engine.currentTimeSec;
  let stream;
  let timer;
  state.voice = { stop: () => {} }; // taken: a second tap can't open the microphone twice
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const recorder = new MediaRecorder(stream);
    const chunks = [];
    const recorded = new Promise((resolve, reject) => {
      recorder.ondataavailable = (e) => chunks.push(e.data);
      recorder.onstop = resolve; // also when the microphone is taken away
      recorder.onerror = () => reject(new Error('The voice note could not be recorded.'));
    });
    recorder.start();
    state.voice = { stop: () => recorder.state !== 'inactive' && recorder.stop() };
    timer = setTimeout(() => state.voice?.stop(), VOICE_NOTE_MAX_SEC * 1000);
    el.btnVoiceNote.classList.add('active');
    el.btnVoiceNote.textContent = '■ Stop Voice Note';
    await recorded;
    const { wavBuffer, durationSec } = await toVoiceWav(new Blob(chunks, { type: recorder.mimeType }));
    return { wavBuffer, durationSec, timeSec };
  } finally {
    clearTimeout(timer);
    stream?.getTracks().forEach((track) => track.stop()); // never leave the microphone on
    state.voice = null;
    el.btnVoiceNote.classList.remove('active');
    el.btnVoiceNote.textContent = '🎙 Voice Note';
  }
}

el.btnVoiceNote.addEventListener('click', async () => {
  if (state.voice) return state.voice.stop();
  if (engine.isRecording || engine.isCountingIn) return showToast('Finish your take first.');
  if (!state.sessionId) return showToast('Open a session link to send voice notes.');
  try {
    const { wavBuffer, durationSec, timeSec } = await recordVoiceNote();
    const voiceDurationSec = Math.max(1, Math.round(durationSec));
    await sendNote(
      {
        kind: 'voice-note',
        author: performer(),
        text: `Voice note (${voiceDurationSec}s) at Bar ${fmtBar(timeSec)}`,
        timeSec,
        bar: barAt(timeSec),
        voiceDurationSec,
      },
      { done: `Pinned ${voiceDurationSec}s voice note!`, wavBuffer }
    );
  } catch (err) {
    showToast(micProblem(err), 4500);
  }
  return undefined;
});

document.querySelectorAll('.m-feel-pill').forEach((btn) => {
  btn.addEventListener('click', async () => {
    const rating = btn.dataset.rating;
    document.querySelectorAll('.m-feel-pill').forEach((b) => {
      b.classList.toggle('selected', b === btn);
      b.setAttribute('aria-pressed', String(b === btn));
    });
    const timeSec = engine.currentTimeSec;
    const text = el.feedbackNote.value.trim() || undefined;
    el.feedbackNote.value = '';
    await sendNote(
      { kind: 'ai-feedback', rating, takeId: el.feedbackTake.value || '', author: performer(), text, timeSec, bar: barAt(timeSec) },
      { done: 'Feel rating sent.' }
    ).catch(showProblem);
  });
});

el.passcodeForm.addEventListener('submit', (e) => {
  e.preventDefault();
  api.passcode = el.passcodeInput.value.trim();
  loadSession().catch(showProblem);
});

window.addEventListener('online', () => {
  updateConnBadge();
  loadSession().catch(showProblem); // also restarts presence and sends what is waiting
});
window.addEventListener('offline', updateConnBadge);
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && state.session) syncPresenceAndComments();
});
window.addEventListener('pagehide', () => {
  state.voice?.stop();
  if (!isLanBridge) api.leave();
});
window.addEventListener('beforeunload', (e) => {
  const wouldLose = engine.isRecording || state.takes.some((t) => t.status !== 'sent' && t.isPersistent !== true);
  if (wouldLose) e.preventDefault(); // "Leave this page?"
});

if (!canUseMic) {
  el.micNotice.classList.remove('hidden');
  for (const button of [el.btnRecord, el.btnArm, el.btnVoiceNote]) button.disabled = true;
  setClick(false); // here people listen first, so the song starts without the click over it
  switchTab('mixer'); // and what they can do is on this page
} else if (isLanBridge) {
  el.btnVoiceNote.disabled = true; // the studio computer keeps written notes only
}

// Keep a copy of this page on the phone, so it opens without a connection
if ('serviceWorker' in navigator) navigator.serviceWorker.register('./sw.js').catch(() => {});

// Hash shortcut routing (#record, #mixer, #timetravel, #feedback)
const initHash = window.location.hash.replace('#', '');
if (['record', 'mixer', 'timetravel', 'feedback'].includes(initHash)) {
  switchTab(initHash);
}

updateConnBadge();
renderSnapshots();
if (!state.sessionId) {
  state.comments = loadLocalNotes();
  renderCommentsAndFeedback();
}
offlineQueue.attachAutoSync({ sync: () => flushQueue() });
if (state.sessionId) loadSession().catch(showProblem);
