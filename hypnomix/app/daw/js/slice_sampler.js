/* HypnoDAW · Slice-to-HypnoSampler tool & chat card wiring (Desktop v2.3.0 D3-e).
   - Registers HX.chatSuggest.registerTool('slice_to_sampler', fn) so Arrange, Session, and Closeup
     suggestion chips ("Make a sampler instrument from slices…", "Make a pad kit from slices") light up.
   - Registers /slice slash command in HX.chatSlash.
   - Wires the `slices` card in HX.chatCards with clean per-slice auditioning, 64-slice bank paging
     (0 overflow at 1440 / 960 / 200% zoom), mode switching, and approval-gated Build HypnoSampler.
   - Enforces the human-first separated-stem guard (never Demucs stems unless explicitly overridden).
   - Every DOM node is built via document.createElement / HX.h (no unescaped HTML sinks). */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});

  const SAMPLER_UID = 'urn:hypnomix:sampler';
  const MAX_ZONES = 64;
  const DEFAULT_BASE_NOTE = 36; /* C1 */
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  /* What says that audio is a separated stem (the same rules as daw_stems.py; the app also reads the note in the stem folder):
     the clip's flag, a folder the split made, or a name that is a separator's own label. Words in a person's own names
     ("My Demucs-free take", "Separated Ways (live)") say nothing. */
  const SEPARATOR_FOLDERS = new Set(['separated', 'demucs', 'htdemucs', 'htdemucs_ft', 'htdemucs_6s', 'hdemucs_mmi', 'mdx', 'mdx_q',
    'mdx_extra', 'mdx_extra_q', 'spleeter', 'deep_stems', 'separated_stems', 'stem_split', 'stems_split', 'stems_out']);
  const STEM_FOLDER_RE = /_(?:4stem|6stem|vocals|drums|drum_explode|vocal_split|de_reverb|htdemucs(?:_ft|_6s)?)_[0-9a-f]{8}(?:[0-9a-f]{8})?$/i;
  const SEPARATED_NAME_RE = /^\s*(?:(?:ht|hd)?demucs(?:_ft|_6s|_mmi)?|spleeter|mdx(?:_extra)?|separated)[\s_:·-]+(?:vocals?|drums?|bass|other|guitar|piano|instrumental|no_vocals|stems?)\s*$/i;

  let activeAudio = null;
  let activeTimer = null;
  let seq = 0;

  function h(sel, attrs, ...kids) {
    if (typeof HX.h === 'function') return HX.h(sel, attrs, ...kids);
    const m = String(sel).match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    const el = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) {
      m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => {
        if (t === '.') el.classList.add(n);
        else el.id = n;
      });
    }
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'style' && typeof v === 'object') {
          for (const sk in v) if (v[sk] != null) el.style[sk] = v[sk];
        } else if (k.startsWith('on')) {
          el.addEventListener(k.slice(2), v);
        } else if (k === 'text') {
          el.textContent = v;
        } else {
          el.setAttribute(k, v === true ? '' : String(v));
        }
      }
    }
    for (const k of kids.flat()) {
      if (k != null && k !== false) el.append(k.nodeType ? k : document.createTextNode(String(k)));
    }
    return el;
  }

  function fmtSec(sec) {
    const n = Number(sec);
    if (!Number.isFinite(n) || n < 0) return '0:00';
    const whole = Math.floor(n);
    const m = Math.floor(whole / 60);
    const s = whole % 60;
    return m + ':' + (s < 10 ? '0' : '') + s;
  }

  function noteName(n) {
    const k = Math.max(0, Math.min(127, Math.round(Number(n) || 0)));
    return NOTE_NAMES[k % 12] + (Math.floor(k / 12) - 2);
  }

  function stateLabel(state) {
    switch (state) {
      case 'open': return '';
      case 'busy': return 'Working…';
      case 'done': return 'Done';
      case 'failed': return 'Failed';
      case 'expired': return 'Closed';
      default: return String(state || '');
    }
  }

  function actionBtnClass(style) {
    if (style === 'primary') return 'btn.sm.hx-card-btn.pri';
    if (style === 'danger') return 'btn.sm.hx-card-btn.danger';
    return 'btn.sm.hx-card-btn.quiet';
  }

  function isSeparatedPath(path) {
    const parts = String(path || '').split(/[\\/]+/).filter(Boolean);
    const file = parts.pop() || '';
    if (!parts.length || file.startsWith('_source_original')) return false;     /* the person's own recording, kept with its stems */
    if (parts.some((p) => SEPARATOR_FOLDERS.has(p.toLowerCase().replace(/[ -]+/g, '_')))) return true;
    return (parts[parts.length - 2] || '').toLowerCase() === 'stems' && STEM_FOLDER_RE.test(parts[parts.length - 1]);
  }

  function isSeparatedSource(track, clip) {
    const flagged = (x) => !!x && !!(x.isSeparatedStem || x.demucs || x.sourceKind === 'demucs_stem' || x.sourceKind === 'separated_stem');
    if (flagged(clip) || flagged(track)) return true;
    if (clip && [clip.path, clip.sourcePath, clip.source].some(isSeparatedPath)) return true;
    return [clip && clip.name, track && track.name].some((n) => SEPARATED_NAME_RE.test(String(n || '')));
  }

  function stopPreview() {
    if (activeTimer) {
      clearTimeout(activeTimer);
      activeTimer = null;
    }
    if (activeAudio) {
      try { activeAudio.pause(); } catch (_) {}
      activeAudio = null;
    }
    if (HX.chatCards && typeof HX.chatCards.stopLocalAudio === 'function') {
      try { HX.chatCards.stopLocalAudio(); } catch (_) {}
    }
  }

  function playSlice(card, idx, range) {
    stopPreview();
    const data = (card && card.data) || {};
    const slices = Array.isArray(data.slices) ? data.slices : [];
    const sliceObj = slices[idx] || null;
    const url = (sliceObj && sliceObj.preview_url) || data.url || '';
    if (!url || typeof Audio !== 'function') return null;

    const usePerSliceFile = !!(sliceObj && sliceObj.preview_url);
    try {
      const a = new Audio(url);
      if (HX.chatCards && HX.chatCards.usePreviewVolume) HX.chatCards.usePreviewVolume(a);
      if (!usePerSliceFile && range && typeof range.from === 'number' && range.from > 0) {
        a.currentTime = range.from;
      }
      activeAudio = a;
      const p = a.play();
      if (p && typeof p.catch === 'function') p.catch(() => {});
      if (!usePerSliceFile && range && typeof range.to === 'number' && range.to > (range.from || 0)) {
        const ms = Math.max(80, Math.round((range.to - (range.from || 0)) * 1000));
        activeTimer = setTimeout(() => {
          if (activeAudio === a) stopPreview();
        }, ms);
      }
      return a;
    } catch (_) {
      return null;
    }
  }

  function drawSlicesWaveform(canvas, peaks, cuts, seconds, activeSlice) {
    if (!canvas || typeof canvas.getContext !== 'function') return;
    const ctx2d = canvas.getContext('2d');
    if (!ctx2d) return;
    const w = canvas.width || 280;
    const ht = canvas.height || 52;
    ctx2d.clearRect(0, 0, w, ht);
    const arr = Array.isArray(peaks) && peaks.length ? peaks : [0.18, 0.42, 0.65, 0.48, 0.72, 0.56, 0.34, 0.24];
    const mid = ht / 2;
    const barW = Math.max(1, w / arr.length);

    if (Array.isArray(cuts) && cuts.length && seconds > 0 && activeSlice != null && activeSlice >= 0) {
      const s0 = cuts[activeSlice] || 0;
      const s1 = activeSlice + 1 < cuts.length ? cuts[activeSlice + 1] : seconds;
      const x0 = Math.max(0, Math.min(w, (s0 / seconds) * w));
      const x1 = Math.max(x0, Math.min(w, (s1 / seconds) * w));
      ctx2d.fillStyle = 'rgba(176, 152, 240, 0.26)';
      ctx2d.fillRect(x0, 0, Math.max(2, x1 - x0), ht);
    }

    ctx2d.fillStyle = 'rgba(176, 152, 240, 0.78)';
    for (let i = 0; i < arr.length; i++) {
      const p = Math.max(0.04, Math.min(1, Number(arr[i]) || 0));
      const bh = Math.max(2, p * (ht - 8));
      ctx2d.fillRect(i * barW, mid - bh / 2, Math.max(1, barW - 0.5), bh);
    }

    if (Array.isArray(cuts) && cuts.length && seconds > 0) {
      ctx2d.strokeStyle = 'rgba(245, 166, 35, 0.9)';
      ctx2d.lineWidth = cuts.length > 32 ? 0.9 : 1.25;
      for (let i = 0; i < cuts.length; i++) {
        const x = Math.round((cuts[i] / seconds) * w) + 0.5;
        ctx2d.beginPath();
        ctx2d.moveTo(x, 0);
        ctx2d.lineTo(x, ht);
        ctx2d.stroke();
      }
    }
  }

  /* ── The track of a build that the person pressed in this window ──
     A build takes seconds, so the press is mostly answered with a card that is still busy; the finished card arrives later,
     with the conversation. Whichever way it comes, its track is added once. A card that was built before (an old chat that is
     opened again) was not pressed here, and adds nothing. */
  const pressedBuilds = new Map();     /* card id -> the revision it was pressed at */
  const addedBuilds = new Set();
  let following = false;

  function settleBuild(card) {
    if (!card || !pressedBuilds.has(card.id)) return;
    const data = card.data || {};
    if (card.state === 'done') {
      pressedBuilds.delete(card.id);
      const key = data.built_id || card.id;
      if (!data.zones_text || addedBuilds.has(key)) return;
      if (commitBuiltSamplerTrack(data)) addedBuilds.add(key);
    } else if (card.state === 'failed' || card.state === 'expired'
        || (card.state === 'open' && (card.rev || 0) > pressedBuilds.get(card.id))) {
      pressedBuilds.delete(card.id);     /* it did not build: nothing to add */
    }
  }

  function followChat() {
    if (following || !HX.chat || typeof HX.chat.subscribe !== 'function') return;
    following = true;
    HX.chat.subscribe((st) => {
      if (!pressedBuilds.size) return;
      st.items.forEach((it) => { if (it && it.card === 'slices') settleBuild(it); });
    });
  }

  /* The chat may be closed while the build runs, and then nobody asks for news of it. */
  function waitForBuild(cardId, triesLeft) {
    if (!pressedBuilds.has(cardId) || triesLeft <= 0) return;
    setTimeout(() => {
      if (!pressedBuilds.has(cardId) || !HX.chat || typeof HX.chat.sync !== 'function') return;
      Promise.resolve(HX.chat.sync(false)).catch(() => {}).then(() => waitForBuild(cardId, triesLeft - 1));
    }, 1000);
  }

  function safeAct(el, card, ctx, actionId, value) {
    if (!ctx || typeof ctx.act !== 'function') return;
    if (card.state !== 'open') return;
    if (el && el.dataset && el.dataset.sending === '1') return;
    if (el && el.dataset) el.dataset.sending = '1';
    const btns = el && el.querySelectorAll ? Array.from(el.querySelectorAll('button[data-card-action]')) : [];
    btns.forEach((b) => { b.disabled = true; });
    const building = actionId === 'build' || actionId === 'go';
    if (building) {
      followChat();
      pressedBuilds.set(card.id, card.rev || 0);
    }
    Promise.resolve()
      .then(() => ctx.act(actionId, value, card))
      .then((res) => {
        if (!building) return;
        const now = (res && res.card) || null;
        if (now) settleBuild(now);
        if (res && res.ok === false && !(now && now.state === 'busy')) pressedBuilds.delete(card.id);
        waitForBuild(card.id, 600);
      }, () => { if (building) pressedBuilds.delete(card.id); })
      .catch(() => {})
      .finally(() => {
        if (el && el.dataset) delete el.dataset.sending;
        if (el && el.dataset && el.dataset.cardState === 'open') {
          btns.forEach((b) => { b.disabled = false; });
        }
      });
  }

  /* ── Enhanced `slices` card renderer registered cleanly into HX.chatCards ── */
  function renderSlicesCard(card, ctx) {
    const state = card.state || 'open';
    const el = h('div.hx-card.hx-card-' + state + '.hx-card-slices', {
      role: 'region',
      'aria-label': card.title || 'Slice preview',
      'data-card-id': card.id || '',
      'data-card-type': 'slices',
      'data-card-rev': String(card.rev != null ? card.rev : 0),
      'data-card-state': state,
      style: { maxWidth: '100%', boxSizing: 'border-box', overflowX: 'hidden' },
    });

    const badge = stateLabel(state);
    el.append(
      h('div.hx-card-h', null,
        h('b.hx-card-title', null, card.title || 'Slices'),
        badge ? h('span.hx-card-badge.st-' + state, null, badge) : null)
    );

    const data = card.data || {};
    const cuts = Array.isArray(data.cuts) ? data.cuts : [];
    const sec = Number(data.seconds) || 0;
    const baseNote = Number.isFinite(Number(data.base_note)) ? Number(data.base_note) : DEFAULT_BASE_NOTE;
    const body = h('div.hx-card-body', { style: { minWidth: '0', maxWidth: '100%' } });
    let activeSlice = -1;
    let activeBank = 0;

    /* Meta row: file name, slice count, duration, mode badge, Stop button */
    const metaRight = h('span.hx-file-len.mono', null,
      cuts.length + ' slice' + (cuts.length === 1 ? '' : 's') + (sec > 0 ? ' · ' + fmtSec(sec) : ''));
    const modeLbl = data.mode_label || (data.mode ? (data.mode.charAt(0).toUpperCase() + data.mode.slice(1)) : '');
    const modeTag = modeLbl ? h('span.hx-ab-pill', {
      'data-slice-mode': data.mode || '',
      title: data.reason || ('Cut mode: ' + modeLbl),
    }, modeLbl + (data.recommended_mode && data.recommended_mode === data.mode ? ' · AI pick' : '')) : null;
    const stopBtn = h('button.btn.sm.hx-card-btn.quiet', {
      type: 'button',
      'aria-label': 'Stop slice audition',
      disabled: true,
      onclick: () => {
        stopPreview();
        activeSlice = -1;
        stopBtn.disabled = true;
        drawSlicesWaveform(canvas, data.peaks, cuts, sec, -1);
        syncActivePill();
      },
    }, '■ Stop');

    const headRow = h('div.hx-file-head', { style: { minWidth: '0', maxWidth: '100%' } },
      h('span.hx-file-name', null, data.name || card.title || 'Slices'),
      modeTag,
      metaRight,
      stopBtn);

    const canvas = h('canvas.hx-wave-canvas.clickable', {
      width: '280',
      height: '52',
      role: 'img',
      'aria-label': 'Waveform with ' + cuts.length + ' slice markers',
      style: { maxWidth: '100%' },
    });
    drawSlicesWaveform(canvas, data.peaks, cuts, sec, activeSlice);

    const sliceStrip = h('div.hx-slice-strip', {
      role: 'group',
      'aria-label': 'Audition individual slices',
      style: { maxWidth: '100%', minWidth: '0' },
    });

    function syncActivePill() {
      if (!sliceStrip.querySelectorAll) return;
      const pills = sliceStrip.querySelectorAll('.hx-slice-pill');
      for (let i = 0; i < pills.length; i++) {
        const pi = Number(pills[i].getAttribute('data-slice-idx'));
        pills[i].classList.toggle('on', pi === activeSlice);
        pills[i].setAttribute('aria-pressed', String(pi === activeSlice));
      }
    }

    const audition = (idx) => {
      if (idx < 0 || idx >= cuts.length) return;
      activeSlice = idx;
      stopBtn.disabled = false;
      drawSlicesWaveform(canvas, data.peaks, cuts, sec, activeSlice);
      const range = { from: cuts[idx], to: idx + 1 < cuts.length ? cuts[idx + 1] : sec };
      if (ctx && typeof ctx.playSlice === 'function') {
        ctx.playSlice(card, idx, range);
      } else {
        playSlice(card, idx, range);
      }
      /* Switch bank automatically if clicking waveform outside current bank */
      const wantBank = Math.floor(idx / 16);
      if (wantBank !== activeBank && cuts.length > 16) {
        activeBank = wantBank;
        renderBankPills();
      } else {
        syncActivePill();
      }
    };

    canvas.addEventListener('click', (e) => {
      if (!cuts.length || sec <= 0 || !canvas.getBoundingClientRect) return;
      const r = canvas.getBoundingClientRect();
      const t = Math.max(0, Math.min(1, (e.clientX - r.left) / Math.max(1, r.width))) * sec;
      let hit = 0;
      for (let i = 0; i < cuts.length; i++) if (cuts[i] <= t) hit = i;
      audition(hit);
    });

    const bankRow = cuts.length > 16 ? h('div.hx-slice-banks', {
      role: 'tablist',
      'aria-label': 'Slice banks',
      style: { display: 'flex', flexWrap: 'wrap', gap: '4px', maxWidth: '100%' },
    }) : null;

    function clearNode(node) {
      if (!node) return;
      if (typeof node.replaceChildren === 'function') {
        node.replaceChildren();
        return;
      }
      node.textContent = '';
      if (Array.isArray(node.children)) node.children.length = 0;
      if (Array.isArray(node.childNodes)) node.childNodes.length = 0;
    }

    function renderBankPills() {
      clearNode(sliceStrip);
      const startIdx = cuts.length > 16 ? activeBank * 16 : 0;
      const endIdx = Math.min(cuts.length, startIdx + 16);
      for (let i = startIdx; i < endIdx; i++) {
        const note = Math.min(127, baseNote + i);
        const pill = h('button.hx-slice-pill' + (i === activeSlice ? '.on' : ''), {
          type: 'button',
          'data-slice-idx': String(i),
          'aria-pressed': String(i === activeSlice),
          'aria-label': 'Play slice ' + (i + 1) + ' (' + noteName(note) + ') at ' + fmtSec(cuts[i]),
          title: 'Slice ' + (i + 1) + ' · ' + noteName(note) + ' · ' + fmtSec(cuts[i]),
          onclick: () => audition(i),
        }, String(i + 1));
        sliceStrip.append(pill);
      }
      if (bankRow) {
        clearNode(bankRow);
        const numBanks = Math.ceil(cuts.length / 16);
        for (let b = 0; b < numBanks; b++) {
          const lo = b * 16 + 1;
          const hi = Math.min(cuts.length, (b + 1) * 16);
          bankRow.append(h('button.hx-mini-btn' + (b === activeBank ? '.on' : ''), {
            type: 'button',
            role: 'tab',
            'aria-selected': String(b === activeBank),
            'data-slice-bank': String(b),
            style: b === activeBank
              ? { borderColor: 'var(--ai, #8578de)', color: 'var(--tx0)', background: 'var(--bg2)' }
              : null,
            onclick: () => { activeBank = b; renderBankPills(); },
          }, lo + '–' + hi));
        }
      }
    }
    renderBankPills();

    body.append(headRow);
    if (data.reason) {
      body.append(h('p.hx-card-q', { style: { margin: '0', fontSize: 'var(--fs-2xs)', color: 'var(--tx2)', overflowWrap: 'anywhere' } }, data.reason));
    }
    body.append(canvas);
    if (bankRow) body.append(bankRow);
    body.append(sliceStrip);
    el.append(body);

    /* Footer: result + approval-gated actions */
    const actions = Array.isArray(card.actions) ? card.actions : [];
    const isOpen = state === 'open';
    const foot = h('div.hx-card-f', { style: { flexWrap: 'wrap', maxWidth: '100%' } });
    if (card.result) {
      foot.append(h('span.hx-card-result', { role: state === 'failed' ? 'alert' : 'status', style: { overflowWrap: 'anywhere' } }, card.result));
    }
    if (isOpen && actions.length) {
      const bar = h('div.hx-card-actions', { role: 'group', 'aria-label': 'Slice sampler actions', style: { flexWrap: 'wrap', maxWidth: '100%' } });
      actions.forEach((a) => {
        bar.append(h('button.' + actionBtnClass(a.style), {
          type: 'button',
          'data-card-action': a.id,
          title: a.title || a.label,
          onclick: () => safeAct(el, card, ctx, a.id, null),
        }, a.label, a.key ? h('kbd.hx-card-kbd', null, a.key) : null));
      });
      foot.append(bar);
    }
    if (foot.childNodes.length) el.append(foot);
    return el;
  }

  /* ── Build a HypnoMix Sampler MIDI track in the DAW session (only after explicit user confirmation) ── */
  function buildTrackFromManifest(manifest, srcTrack, srcClip) {
    const id = 'slice-sampler-track-' + (++seq);
    const clipId = 'slice-sampler-clip-' + seq;
    const baseName = (manifest && (manifest.name || manifest.track_name || manifest.trackName))
      || (srcClip && srcClip.name)
      || (srcTrack && srcTrack.name)
      || 'Sliced Sampler';
    const zonesText = String((manifest && (manifest.zonesText || manifest.zones_text)) || '');
    const parsedZones = (HX.samplerUI && typeof HX.samplerUI.parseZones === 'function' && zonesText)
      ? HX.samplerUI.parseZones(zonesText)
      : (Array.isArray(manifest && manifest.zones) ? manifest.zones.slice(0, MAX_ZONES) : []);
    const baseNote = Number.isFinite(Number(manifest && (manifest.baseNote != null ? manifest.baseNote : manifest.base_note)))
      ? Number(manifest.baseNote != null ? manifest.baseNote : manifest.base_note)
      : DEFAULT_BASE_NOTE;
    const pads = Array.isArray(manifest && manifest.pads) ? manifest.pads : parsedZones.map((z, i) => ({
      index: i,
      note: z.rootKey != null ? z.rootKey : (z.root_key != null ? z.root_key : (baseNote + i)),
      name: 'Slice ' + (i + 1),
      path: z.path || '',
    }));

    const samplerDev = {
      name: 'HypnoMix Sampler',
      uid: SAMPLER_UID,
      pluginId: 'lv2:' + SAMPLER_UID,
      kind: 'drum_rack',
      isInstrument: true,
      on: true,
      real: false,
      index: 0,
      samplePath: parsedZones[0] ? parsedZones[0].path : '',
      zones: parsedZones,
      params: [
        { n: 'Start', symbol: 'start', v: 0, min: 0, max: 1 },
        { n: 'End', symbol: 'end', v: 1, min: 0, max: 1 },
        { n: 'Loop', symbol: 'loop', v: 0, min: 0, max: 1 },
      ],
    };

    /* the card knows where in the song its audio begins: the new clip lies there and plays the slices as they were
       recorded, ready to be moved around. Without that (the page outside the app) the clip is empty */
    const slices = Array.isArray(manifest && manifest.slices) ? manifest.slices : [];
    const atSec = manifest && manifest.at_sec != null ? Number(manifest.at_sec) : NaN;
    const placed = slices.length > 0 && Number.isFinite(atSec) && typeof HX.secToBeats === 'function'
      && !!(HX.sliceMidi && HX.sliceMidi.toClipNotes);
    const start = placed ? HX.secToBeats(Math.max(0, atSec)) : (Number(srcClip && srcClip.start) || 0);
    const whole = placed ? Math.max(0, ...slices.map((s) => Number(s && s.end) || 0)) : 0;
    const len = placed ? Math.max(0.25, HX.secToBeats(whole)) : Math.max(4, Number(srcClip && srcClip.len) || 4);
    const padNote = (i, s) => (manifest.pads && manifest.pads[i] && manifest.pads[i].note != null ? manifest.pads[i].note : s.note);
    const notes = placed ? HX.sliceMidi.toClipNotes(slices.map((s, i) => ({
      startBeats: HX.secToBeats(Number(s.start) || 0),
      lengthBeats: HX.secToBeats(Math.max(0.01, (Number(s.end) || 0) - (Number(s.start) || 0))),
      note: padNote(i, s),
      velocity: 127,                   /* a slice already is as loud as it was played */
    })), start) : [];
    const starterClip = {
      id: clipId,
      name: baseName + ' (Slices)',
      kind: 'midi',
      start,
      len,
      fadeIn: 0,
      fadeOut: 0,
      gainDb: 0,
      muted: false,
      real: false,
      notes,
      notesLoaded: true,
      sourceTrackId: srcTrack ? srcTrack.id : null,
      sourceClipId: srcClip ? srcClip.id : null,
    };

    return {
      id,
      name: (manifest && (manifest.trackName || manifest.track_name)) || (baseName + ' · HypnoSampler'),
      color: '#a78bfa',
      kind: 'midi',
      role: 'drums',
      isBus: false,
      real: false,
      clips: [starterClip],
      devices: [samplerDev],
      sends: [],
      faderDb: 0,
      pan: 0,
      mute: false,
      solo: false,
      arm: true,
      height: 64,
      meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false },
      drumRack: {
        pads: pads.slice(0, 16).map((p, i) => ({
          note: Number.isFinite(Number(p.note)) ? Number(p.note) : (baseNote + i),
          pitch: Number.isFinite(Number(p.note)) ? Number(p.note) : (baseNote + i),
          name: String(p.name || ('Slice ' + (i + 1))),
          path: String(p.path || ''),
        })),
      },
      slicePlan: {
        instrument: 'sampler',
        clipPath: parsedZones[0] ? parsedZones[0].path : '',
        baseNote,
        sliceCount: parsedZones.length,
        zones: parsedZones,
        zonesText: zonesText || (HX.samplerUI && HX.samplerUI.serializeZones ? HX.samplerUI.serializeZones(parsedZones) : ''),
      },
    };
  }

  function commitBuiltSamplerTrack(manifest, srcTrack, srcClip) {
    if (!HX.S || !HX.S.session || !Array.isArray(HX.S.session.tracks)) return null;
    if (typeof HX.commit !== 'function' || !HX.opHandlers || !HX.opHandlers.sliceMidiTrack) return null;
    const trackSpec = buildTrackFromManifest(manifest, srcTrack, srcClip);
    HX.commit('Slice to HypnoSampler: ' + trackSpec.name, [{
      trackId: '',
      param: 'sliceMidiTrack',
      key: 'slice_to_sampler',
      srcTrackId: srcTrack ? srcTrack.id : null,
      srcClipId: srcClip ? srcClip.id : null,
      before: null,
      after: trackSpec,
    }]);
    if (HX.toast) HX.toast('Added ' + trackSpec.name + ' (' + (trackSpec.slicePlan.sliceCount || 0) + ' zones)');
    return trackSpec;
  }

  /* ── Resolve current audio clip or whole audio track from selection ── */
  function resolveTarget(opts) {
    const o = opts || {};
    const S = HX.S || {};
    const ui = S.ui || {};
    const tracks = (S.session && Array.isArray(S.session.tracks)) ? S.session.tracks : [];
    let track = o.track || (ui.trackId && typeof HX.track === 'function' ? HX.track(ui.trackId) : null)
      || tracks.find((t) => t && t.id === ui.trackId)
      || null;
    let clip = o.clip || null;
    if (!clip && ui.clipId && typeof HX.findClip === 'function') {
      const hit = HX.findClip(ui.clipId);
      if (hit && hit.clip) {
        clip = hit.clip;
        if (!track && hit.track) track = hit.track;
      }
    }
    if (!track) {
      track = tracks.find((t) => t && t.kind === 'audio' && Array.isArray(t.clips) && t.clips.length) || null;
    }
    if (!clip && track && Array.isArray(track.clips) && track.clips.length) {
      clip = track.clips.find((c) => c && c.kind === 'audio') || track.clips[0] || null;
    }
    return { track, clip };
  }

  function buildDemoPreviewCard(track, clip, opts) {
    const o = opts || {};
    const lenBeats = Math.max(2, Number(clip && clip.len) || 8);
    const bpm = Number((HX.S && HX.S.session && (HX.S.session.tempo || HX.S.session.bpm)) || 120) || 120;
    const sec = Math.max(1.0, Number(((lenBeats * 60) / bpm).toFixed(2)));
    const count = Math.max(2, Math.min(MAX_ZONES, Number(o.count) || 8));
    const mode = o.mode || 'transients';
    const cuts = [];
    for (let i = 0; i < count; i++) cuts.push(Number(((i / count) * sec).toFixed(4)));
    const peaks = [];
    for (let i = 0; i < 64; i++) {
      const ph = (i % Math.max(2, Math.round(64 / count))) / Math.max(2, Math.round(64 / count));
      peaks.push(Number(Math.max(0.12, Math.min(0.95, 0.9 * Math.exp(-ph * 2.2) + 0.12)).toFixed(3)));
    }
    const name = (clip && clip.name) || (track && track.name) || 'Selected Audio';
    return {
      id: 'demo-slices-' + (++seq),
      rev: 1,
      kind: 'card',
      card: 'slices',
      v: 1,
      title: 'Slice ' + name + ' for HypnoSampler (' + (mode.charAt(0).toUpperCase() + mode.slice(1)) + ')',
      state: 'open',
      data: {
        name,
        seconds: sec,
        peaks,
        cuts,
        url: '',
        mode,
        mode_label: mode.charAt(0).toUpperCase() + mode.slice(1),
        recommended_mode: 'transients',
        reason: 'Audition slices below, then confirm to build a HypnoSampler instrument.',
        slice_count: cuts.length,
        base_note: DEFAULT_BASE_NOTE,
        layout: o.layout || 'pads',
        source_path: String((clip && (clip.path || clip.sourcePath || clip.source)) || ''),
      },
      actions: [
        { id: 'less', label: 'Fewer', style: 'quiet' },
        { id: 'more', label: 'More', style: 'quiet' },
        { id: 'mode', label: 'Try Notes', style: 'quiet' },
        { id: 'build', label: 'Build HypnoSampler (' + cuts.length + ')', style: 'primary' },
        { id: 'cancel', label: 'Cancel', style: 'quiet' },
      ],
      result: '',
    };
  }

  /* ── Main entry point invoked by HX.chatSuggest tool `slice_to_sampler` or `/slice` ── */
  async function runSliceToSampler(opts) {
    const o = opts || {};
    /* a file dropped into the chat stands for itself: it has nothing to do with the selected track */
    const { track, clip } = o.path ? { track: null, clip: { kind: 'audio', name: o.name || '', path: o.path } } : resolveTarget(o);
    if (!track && !clip) {
      if (HX.toast) HX.toast('Select an audio clip or audio track first to slice into HypnoSampler.', 3200);
      return { ok: false, error: 'no_audio_selected' };
    }

    if (!o.allowSeparatedStems && isSeparatedSource(track, clip)) {
      const msg = 'Human-first guard: build sampler instruments from your own recorded clips or tracks rather than AI-separated stems.';
      if (HX.toast) HX.toast(msg, 4200);
      return { ok: false, error: 'separated_stem_refused', message: msg };
    }

    const bpm = Number((HX.S && HX.S.session && (HX.S.session.tempo || HX.S.session.bpm)) || o.bpm || 120) || 120;
    const stems = HX.stemSeparate || {};
    let atSec = null;
    const asksApp = !!(HX.api && HX.api.inApp && typeof HX.api.post === 'function' && typeof stems.clipFile === 'function');
    let clipPath = String(o.path || (clip && (clip.path || clip.sourcePath || clip.source)) || '');
    let trackClips = (!clipPath && track && Array.isArray(track.clips))
      ? track.clips.filter((c) => c && (c.path || c.sourcePath || c.source)).map((c) => ({
          path: c.path || c.sourcePath || c.source,
          start_sec: Number(c.start || 0) * (60 / bpm),
          gain_db: Number(c.gainDb || 0),
        }))
      : [];
    /* a dropped file plays from the playhead, as it would if it were brought in as a track */
    if (o.path && asksApp && typeof HX.pos === 'function') atSec = Math.max(0, typeof HX.beatsToSec === 'function' ? HX.beatsToSec(HX.pos()) : HX.pos() * (60 / bpm));
    if (asksApp && !o.path) {
      /* in the app each clip gives the file with exactly what it plays: a cut clip is not sliced as its whole recording */
      const wanted = clip && clip.kind === 'audio' ? [clip]
        : ((track && Array.isArray(track.clips)) ? track.clips.filter((c) => c && c.kind === 'audio' && !c.muted) : []);
      const got = [];
      try {
        for (const c of wanted) {
          const f = await stems.clipFile(c);
          if (!f.path) throw new Error(stems.NO_CLIP_FILE);
          if (f.separated && !o.allowSeparatedStems) throw new Error('This audio ' + (/^it /.test(f.separated) ? f.separated.replace(/^it /, '') : 'is a separated stem') + '. Build sampler instruments from your own recorded clips or tracks.');
          got.push({ path: f.path, start_sec: Number(c.start || 0) * (60 / bpm), gain_db: Number(f.gainDb || 0) });
        }
        if (!got.length) throw new Error('There is no audio clip here to slice.');
      } catch (e) {
        const errText = (e && e.message) || String(e);
        if (HX.toast) HX.toast(errText, 5500);
        return { ok: false, error: errText };
      }
      /* where the audio begins in the song; a track's clips are placed from its first one, not from the song's start */
      atSec = Math.min(...got.map((g) => g.start_sec));
      clipPath = clip && clip.kind === 'audio' ? got[0].path : '';
      trackClips = clipPath ? [] : got.map((g) => Object.assign({}, g, { start_sec: g.start_sec - atSec }));
    }

    const canPost = !!(HX.api && HX.api.inApp !== false && typeof HX.api.post === 'function' && (clipPath || trackClips.length));
    if (canPost) {
      const payload = {
        mode: o.mode || 'auto',
        bpm,
        max_slices: Math.max(2, Math.min(MAX_ZONES, Number(o.maxSlices || o.count || 16))),
        layout: o.layout || 'pads',
        track_name: (track && track.name) || '',
        clip_name: (clip && clip.name) || '',
        emit_card: true,
      };
      if (o.allowSeparatedStems) payload.allow_separated_stems = true;
      if (clipPath) payload.path = clipPath;
      else payload.clips = trackClips;
      if (atSec != null) payload.at_sec = atSec;

      try {
        const res = await HX.api.post('/api/daw/slice-sampler/preview', payload);
        if (res && res.ok) {
          if (HX.chat && typeof HX.chat.sync === 'function') HX.chat.sync(false);
          if (HX.toast) HX.toast('Slice preview ready in Assistant chat (' + (res.slices ? res.slices.length : 0) + ' slices).');
          return res;
        }
        const errText = (res && res.error) || 'Could not slice audio.';
        if (HX.toast) HX.toast(errText, 4000);
        return { ok: false, error: errText };
      } catch (e) {
        const errText = (e && e.message) || String(e);
        if (HX.toast) HX.toast('Slice preview failed: ' + errText, 4000);
        return { ok: false, error: errText };
      }
    }

    /* Offline / Demo fallback: return an approval-gated preview card without mutating the session */
    const card = buildDemoPreviewCard(track, clip, o);
    if (HX.toast) HX.toast('Slice preview ready (' + card.data.cuts.length + ' slices) — audition and confirm to build.');
    return {
      ok: true,
      demo: true,
      card,
      confirmBuild: () => {
        const zones = card.data.cuts.map((c, i) => {
          const nextC = i + 1 < card.data.cuts.length ? card.data.cuts[i + 1] : card.data.seconds;
          const note = Math.min(127, DEFAULT_BASE_NOTE + i);
          return {
            path: card.data.source_path || (card.data.name + '.wav'),
            loKey: note,
            hiKey: note,
            rootKey: note,
            loVel: 0,
            hiVel: 127,
            rrGroup: 0,
            rrIdx: 0,
            gainDb: 0,
            pan: 0,
            tuneCents: 0,
            start: Number((c / card.data.seconds).toFixed(4)),
            end: Number((nextC / card.data.seconds).toFixed(4)),
            loop: 0,
          };
        });
        return commitBuiltSamplerTrack({
          name: card.data.name,
          trackName: card.data.name + ' · HypnoSampler (' + zones.length + ' slices)',
          baseNote: DEFAULT_BASE_NOTE,
          zones,
        }, track, clip);
      },
    };
  }

  /* ── Register with HX.chatCards, HX.chatSuggest, and HX.chatSlash ── */
  if (HX.chatCards && typeof HX.chatCards.register === 'function') {
    HX.chatCards.register('slices', { render: renderSlicesCard });
  }
  if (HX.chatSuggest && typeof HX.chatSuggest.registerTool === 'function') {
    HX.chatSuggest.registerTool('slice_to_sampler', runSliceToSampler);
  }
  if (HX.chatSlash && typeof HX.chatSlash.register === 'function') {
    HX.chatSlash.register({
      name: 'slice',
      desc: 'Slice selected clip or track into a HypnoSampler instrument',
      available: () => {
        const t = resolveTarget({});
        return !!(t.track || t.clip);
      },
      run: (args) => {
        const modeArg = String(args || '').trim().toLowerCase();
        const mode = (modeArg === 'transients' || modeArg === 'notes' || modeArg === 'beats') ? modeArg : 'auto';
        return runSliceToSampler({ mode });
      },
    });
  }

  HX.sliceSampler = {
    run: runSliceToSampler,
    playSlice,
    stopPreview,
    renderSlicesCard,
    buildTrackFromManifest,
    commitBuiltSamplerTrack,
    buildDemoPreviewCard,
    isSeparatedSource,
    MAX_ZONES,
  };
})();
