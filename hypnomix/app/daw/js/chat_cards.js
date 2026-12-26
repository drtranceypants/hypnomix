/* HypnoDAW · Chat Card Registry (HX.chatCards).
   Contract: docs/plans/chat-component.md & hypnomix/app/chat_cards.py.
   Built-in card types: choices, ab, fixlist, job, file, slices.
   Unknown types render their title, result, and actions as plain buttons so older pages never break.
   Every DOM node is built via document.createElement / HX.h (no unescaped HTML sinks). */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const registry = Object.create(null);
  const DRAG_TYPE = 'application/x-hypnomix-chat-card';
  let activeAudio = null;
  const abMemory = new Map();    /* card id -> what the person did on that A/B card */
  let lastPreview = null;        /* the last thing the chat played, whoever made the player */
  let previewDb = 0;             /* how much quieter than the file previews play (a browser player cannot go above the file) */

  function cardDragPayload(card) {
    if (!card || typeof card !== 'object') return null;
    const type = String(card.card || '');
    if (type !== 'file' && type !== 'ab' && type !== 'slices') return null;
    const data = card.data || {};
    const sideB = data.b && typeof data.b === 'object' ? data.b : null;
    const sideA = data.a && typeof data.a === 'object' ? data.a : null;
    const path = data.path || data.file || (sideB && sideB.path) || (sideA && sideA.path) || '';
    const url = data.url || (sideB && sideB.url) || (sideA && sideA.url) || '';
    if (!path && !url) return null;
    const secNum = Number(data.seconds != null ? data.seconds : (data.range && data.range.to > data.range.from ? data.range.to - data.range.from : 0));
    const bpmNum = Number(data.bpm || 0);
    return {
      cardId: card.id || '',
      cardType: type,
      name: String(data.name || card.title || 'Chat audio'),
      path: String(path || ''),
      url: String(url || ''),
      seconds: Number.isFinite(secNum) && secNum > 0 ? secNum : null,
      bpm: Number.isFinite(bpmNum) && bpmNum > 0 ? bpmNum : null,
    };
  }

  function bindCardDrag(el, card) {
    const payload = cardDragPayload(card);
    if (!payload || !el || !el.setAttribute || !el.addEventListener) return;
    if (el.getAttribute && el.getAttribute('data-drag-audio') === '1') return;    /* one listener per card */
    el.setAttribute('draggable', 'true');
    el.setAttribute('data-drag-audio', '1');
    if (el.classList && el.classList.add) el.classList.add('hx-card-draggable');
    if (!el.getAttribute('title')) el.setAttribute('title', 'Drag onto Arrange or Session lanes to import');
    el.addEventListener('dragstart', (e) => {
      HX._dragChatCard = payload;
      if (!e || !e.dataTransfer) return;
      e.dataTransfer.effectAllowed = 'copy';
      try {
        e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(payload));
        e.dataTransfer.setData('text/plain', payload.name);
        if (payload.cardType === 'file' && payload.path) {      /* what the chat's own drop field reads */
          e.dataTransfer.setData('application/x-hypnomix-audio', JSON.stringify({
            path: payload.path,
            name: payload.name,
            seconds: payload.seconds || 0,
            attachment_id: (card.data && card.data.attachment_id) || '',
          }));
        }
      } catch (_) {}
    });
    el.addEventListener('dragend', () => {
      if (HX._dragChatCard === payload) HX._dragChatCard = null;
    });
  }

  /* A card drawn again gets a new element, and the old one, being out of the page, never hears its dragend: without this
     the page would take every later drag for this card. */
  function forgetDrag(card) {
    if (card && HX._dragChatCard && HX._dragChatCard.cardId === (card.id || '')) HX._dragChatCard = null;
  }

  /* The card being dragged, or null. Only what the drag itself carries says so: HX._dragChatCard can be left over from
     an earlier drag, and must never turn a file dropped from the Finder into that old card. */
  function readDragPayload(dt) {
    if (!dt || !Array.from(dt.types || []).includes(DRAG_TYPE)) return null;
    if (dt && typeof dt.getData === 'function') {
      try {
        const raw = dt.getData(DRAG_TYPE);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed && typeof parsed === 'object' && (parsed.path || parsed.url)) return parsed;
        }
      } catch (_) {}
    }
    return HX._dragChatCard || null;
  }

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

  function fmtEta(sec) {
    const n = Number(sec);
    if (!Number.isFinite(n) || n <= 0) return '';
    if (n < 60) return '~' + Math.max(1, Math.round(n)) + ' s left';
    const m = Math.floor(n / 60);
    const s = Math.round(n % 60);
    return '~' + m + 'm ' + (s > 0 ? s + 's ' : '') + 'left';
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

  function safeAct(el, card, ctx, actionId, value) {
    if (!ctx || typeof ctx.act !== 'function') return;
    if (card.state !== 'open') return;
    if (el && el.dataset && el.dataset.sending === '1') return;
    if (el && el.dataset) el.dataset.sending = '1';
    const btns = el && el.querySelectorAll ? Array.from(el.querySelectorAll('button[data-card-action]')) : [];
    btns.forEach((b) => { b.disabled = true; });
    Promise.resolve()
      .then(() => ctx.act(actionId, value, card))
      .then((res) => {
        if (typeof HX.emit === 'function') HX.emit('chat-card-action', { card, actionId, value, res });
        return res;
      })
      .catch(() => {})
      .finally(() => {
        if (el && el.dataset) delete el.dataset.sending;
        if (el && el.dataset && el.dataset.cardState === 'open') {
          btns.forEach((b) => { b.disabled = false; });
        }
      });
  }

  function drawWaveform(canvas, peaks, cuts, seconds, activeSlice) {
    if (!canvas || typeof canvas.getContext !== 'function') return;
    const ctx2d = canvas.getContext('2d');
    if (!ctx2d) return;
    const w = canvas.width || 280;
    const ht = canvas.height || 52;
    ctx2d.clearRect(0, 0, w, ht);
    const arr = Array.isArray(peaks) && peaks.length ? peaks : [0.15, 0.35, 0.5, 0.4, 0.65, 0.55, 0.3, 0.2];
    const mid = ht / 2;
    const barW = Math.max(1, w / arr.length);

    if (Array.isArray(cuts) && cuts.length && seconds > 0 && activeSlice != null && activeSlice >= 0) {
      const s0 = cuts[activeSlice] || 0;
      const s1 = activeSlice + 1 < cuts.length ? cuts[activeSlice + 1] : seconds;
      const x0 = Math.max(0, Math.min(w, (s0 / seconds) * w));
      const x1 = Math.max(x0, Math.min(w, (s1 / seconds) * w));
      ctx2d.fillStyle = 'rgba(176, 152, 240, 0.22)';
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
      ctx2d.lineWidth = 1.25;
      for (let i = 0; i < cuts.length; i++) {
        const x = Math.round((cuts[i] / seconds) * w) + 0.5;
        ctx2d.beginPath();
        ctx2d.moveTo(x, 0);
        ctx2d.lineTo(x, ht);
        ctx2d.stroke();
      }
    }
  }

  function stopLocalAudio() {
    if (activeAudio) {
      try { activeAudio.pause(); } catch (_) {}
      activeAudio = null;
    }
    abMemory.forEach((m) => { if (m.playing && m.sync) m.sync(''); });   /* no card says it plays when nothing does */
  }

  /* What the person did on an A/B card. The chat draws a card again whenever the server has news of it, and the card
     that is drawn then goes on where the old one was: what plays, "I prefer B", and what is typed under "Change it".
     New clips are a new question. */
  function abMemoryOf(card) {
    const data = card.data || {};
    if (!card.id || card.state !== 'open') { if (card.id) abMemory.delete(card.id); return {}; }
    const clips = [data.a, data.b].map((x) => (x && x.url) || '').join('|');
    let m = abMemory.get(card.id);
    if (!m || m.clips !== clips) {
      if (abMemory.size >= 40) abMemory.delete(abMemory.keys().next().value);
      m = { clips };
      abMemory.set(card.id, m);
    }
    return m;
  }

  /* Every player of a preview goes through here, so that "louder" and "softer" reach it. */
  function usePreviewVolume(audio) {
    lastPreview = audio;
    if (audio) audio.volume = Math.pow(10, previewDb / 20);
    return audio;
  }

  /* Louder or softer for what the chat plays. The song, its faders and its undo steps are not touched. -> what to say */
  function nudgePreviewVolume(deltaDb) {
    const next = Math.max(-40, Math.min(0, previewDb + (Number(deltaDb) || 0)));
    const moved = next !== previewDb;
    previewDb = next;
    if (lastPreview) usePreviewVolume(lastPreview);
    if (!moved) return 'Previews are already at their ' + (deltaDb > 0 ? 'loudest' : 'quietest') + '. The mix was not changed.';
    return 'Previews ' + (deltaDb > 0 ? 'louder' : 'softer') + ' (' + (next ? '−' + Math.abs(next) : '0') + ' dB). The mix was not changed.';
  }

  function playViaHostOrAudio(ctx, url, range, card) {
    if (ctx && typeof ctx.playAudio === 'function') {
      return ctx.playAudio(url, range, card);
    }
    if (!url || typeof Audio !== 'function') return null;
    stopLocalAudio();
    try {
      const a = usePreviewVolume(new Audio(url));
      if (range && typeof range.from === 'number' && range.from > 0) {
        a.currentTime = range.from;
      }
      activeAudio = a;
      a.onended = () => { if (activeAudio === a) stopLocalAudio(); };
      a.play().catch(() => {});
      return a;
    } catch (_) {
      return null;
    }
  }

  function cardShell(card, extraCls) {
    const state = card.state || 'open';
    const el = h('div.hx-card.hx-card-' + state + (extraCls ? '.' + extraCls : ''), {
      role: 'region',
      'aria-label': card.title || 'Card',
      'data-card-id': card.id || '',
      'data-card-type': card.card || 'unknown',
      'data-card-rev': String(card.rev != null ? card.rev : 0),
      'data-card-state': state,
    });
    const badge = stateLabel(state);
    el.append(
      h('div.hx-card-h', null,
        h('b.hx-card-title', null, card.title || 'Card'),
        badge ? h('span.hx-card-badge.st-' + state, null, badge) : null)
    );
    return el;
  }

  /* What a file's card offers depends on the page: new tracks, slices and the reference deck need the DAW's page;
     the page of the songs (ctx.songs) adds a file to them. */
  const NEEDS_DAW = ['import', 'remix', 'sampler', 'reference'];
  const usable = (ctx, id) => (ctx && ctx.songs ? !NEEDS_DAW.includes(id) : id !== 'songs');

  function appendFooter(el, card, ctx, customActions) {
    const actions = Array.isArray(customActions) ? customActions : (Array.isArray(card.actions) ? card.actions : []);
    const isOpen = card.state === 'open';
    const foot = h('div.hx-card-f');
    if (card.result) {
      foot.append(h('span.hx-card-result', { role: card.state === 'failed' ? 'alert' : 'status' }, card.result));
    }
    if (isOpen && actions.length) {
      const bar = h('div.hx-card-actions', { role: 'group', 'aria-label': 'Card actions' });
      actions.forEach((a) => {
        const btn = h('button.' + actionBtnClass(a.style), {
          type: 'button',
          'data-card-action': a.id,
          title: a.title || a.label,
          onclick: () => safeAct(el, card, ctx, a.id, null),
        }, a.label, a.key ? h('kbd.hx-card-kbd', null, a.key) : null);
        bar.append(btn);
      });
      foot.append(bar);
    }
    if (foot.childNodes.length) el.append(foot);
  }

  /* ── 1. choices ── */
  function renderChoices(card, ctx) {
    const el = cardShell(card, 'hx-card-choices');
    const data = card.data || {};
    const body = h('div.hx-card-body');
    if (data.question && data.question !== card.title) {
      body.append(h('p.hx-card-q', null, data.question));
    }
    const isOpen = card.state === 'open';
    const pickedId = data.answer && data.answer.id;
    const pickedLabel = (data.answer && data.answer.label) || card.result || '';
    const list = h('div.hx-choice-list', { role: 'group', 'aria-label': data.question || card.title || 'Choices' });
    const options = Array.isArray(data.options) ? data.options : [];
    (data.reply === 'attachments_batch' ? options.filter((o) => usable(ctx, o.id)) : options).forEach((o) => {
      const picked = pickedId ? pickedId === o.id : (card.state === 'done' && pickedLabel === o.label);
      const btn = h('button.hx-choice-opt' + (o.recommended ? '.rec' : '') + (picked ? '.picked' : ''), {
        type: 'button',
        disabled: !isOpen,
        'data-card-action': 'choose',
        'data-choice-id': o.id,
        'aria-pressed': String(!!picked),
        onclick: () => safeAct(el, card, ctx, 'choose', o.id),
      },
        h('span.hx-choice-top', null,
          h('span.hx-choice-lbl', null, o.label),
          o.recommended ? h('span.hx-choice-rec', null, 'Recommended') : null,
          picked ? h('span.hx-choice-check', { 'aria-hidden': 'true' }, '✓') : null),
        o.why ? h('span.hx-choice-why', null, o.why) : null);
      list.append(btn);
    });
    body.append(list);

    if (data.other !== false && isOpen) {
      const inp = h('input.hx-choice-other-in', {
        type: 'text',
        placeholder: 'Something else…',
        'aria-label': 'Something else',
      });
      const go = h('button.btn.sm.hx-card-btn.quiet', {
        type: 'button',
        'data-card-action': 'other',
        onclick: () => {
          const val = (inp.value || '').trim();
          if (!val) { inp.focus(); return; }
          safeAct(el, card, ctx, 'other', val);
        },
      }, 'Send');
      inp.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { e.preventDefault(); go.click(); }
      });
      body.append(h('div.hx-choice-other', null, inp, go));
    }
    el.append(body);
    appendFooter(el, card, ctx, []);
    return el;
  }

  /* ── 2. ab ── */
  function renderAB(card, ctx) {
    const el = cardShell(card, 'hx-card-ab');
    const data = card.data || {};
    const body = h('div.hx-card-body');
    const a = data.a || { label: 'A (now)', note: '' };
    const b = data.b || { label: 'B (proposed)', note: '' };

    const meta = h('div.hx-ab-meta');
    if (data.badge) meta.append(h('span.hx-ab-pill.hx-ab-badge', null, data.badge));
    if (data.where) meta.append(h('span.hx-ab-where', null, data.where));
    if (data.matched) meta.append(h('span.hx-ab-pill', null, data.matched));
    /* the pair may have been made after this card was posted */
    const RR = HX.realReview;
    const clips = !data.guided_review || data.clips !== false || !!(RR && RR.hasAB && RR.hasAB(data.finding_id));
    const how = clips ? '' : (data.made_by || 'hand');      /* nothing to compare yet: who makes the fix, and how to hear it */
    const noPair = how === 'file' && !!(RR && RR.noAB && RR.noAB(data.finding_id));
    if (how === 'file' && !noPair) meta.append(h('span.hx-ab-pill.hx-ab-noclips', { title: 'hypnomix ab makes them' }, 'No A/B clips yet'));
    if (data.range && typeof data.range.from === 'number' && typeof data.range.to === 'number') {
      meta.append(h('span.hx-ab-range.mono', null, fmtSec(data.range.from) + ' – ' + fmtSec(data.range.to)));
    }
    if (meta.childNodes.length) body.append(meta);
    if (data.why) body.append(h('p.hx-ab-why', null, data.why));
    if (data.stale_note) body.append(h('p.hx-ab-why.hx-ab-stale', null, data.stale_note));

    const mem = abMemoryOf(card);
    const btnA = h('button.hx-ab-side', { type: 'button', 'aria-pressed': 'false', 'data-ab-side': 'a' },
      h('span.hx-ab-tag', null, 'A'),
      h('span.hx-ab-info', null, h('b', null, a.label || 'Now'), a.note ? h('small', null, a.note) : null));
    const btnB = h('button.hx-ab-side', { type: 'button', 'aria-pressed': 'false', 'data-ab-side': 'b' },
      h('span.hx-ab-tag', null, 'B'),
      h('span.hx-ab-info', null, h('b', null, b.label || 'With fix'), b.note ? h('small', null, b.note) : null));
    const btnStop = h('button.btn.sm.hx-ab-stop', { type: 'button', 'aria-label': 'Stop A/B preview', disabled: true }, '■ Stop');

    const syncPlay = (side) => {
      mem.playing = side;
      if (side) mem.heard = true;
      btnA.classList.toggle('playing', side === 'a');
      btnB.classList.toggle('playing', side === 'b');
      btnA.setAttribute('aria-pressed', String(side === 'a'));
      btnB.setAttribute('aria-pressed', String(side === 'b'));
      btnStop.disabled = !side;
      paintPick();
    };
    mem.sync = syncPlay;
    /* Which side the person keeps, asked once they have played one. It goes to Taste Memory; playing alone never does. */
    const pick = data.guided_review && clips && HX.guidedReview && HX.guidedReview.pickAB;
    const keepSide = (side) => h('button.btn.sm.quiet', {
      type: 'button',
      'data-ab-pick': side,
      onclick: async () => {
        mem.picked = side;
        mem.paint();
        try {
          await pick(side, card);
          mem.said = 'Noted: you prefer ' + side.toUpperCase();
        } catch (e) {
          mem.picked = '';
          mem.said = (e && e.message) || 'That was not saved';
        }
        mem.paint();                     /* the card may have been drawn again meanwhile: the one on the screen says it */
      },
    }, 'I prefer ' + side.toUpperCase());
    const said = h('span.hx-ab-picked', { role: 'status' });
    const keepBtns = pick ? [keepSide('a'), keepSide('b')] : [];
    const keep = pick ? h('div.hx-ab-keep', { hidden: true, role: 'group', 'aria-label': 'Which one do you prefer?' }, keepBtns[0], keepBtns[1], said) : null;
    const paintPick = () => {
      if (!keep) return;
      keep.hidden = !mem.heard;
      keepBtns.forEach((x) => { x.disabled = !!mem.picked; });
      if (said.textContent !== (mem.said || '')) said.textContent = mem.said || '';
    };
    mem.paint = paintPick;
    const triggerPlay = (side) => {
      if (mem.playing === side) {
        if (ctx && typeof ctx.stopAB === 'function') ctx.stopAB(card);
        else stopLocalAudio();
        syncPlay('');
        return;
      }
      if (ctx && typeof ctx.playAB === 'function') ctx.playAB(side, card);
      else if (data[side] && data[side].url) playViaHostOrAudio(ctx, data[side].url, data.range, card);
      syncPlay(side);
    };
    btnA.addEventListener('click', () => triggerPlay('a'));
    btnB.addEventListener('click', () => triggerPlay('b'));
    btnStop.addEventListener('click', () => {
      if (ctx && typeof ctx.stopAB === 'function') ctx.stopAB(card);
      else stopLocalAudio();
      syncPlay('');
    });

    if (!how) body.append(h('div.hx-ab-sides', { role: 'group', 'aria-label': 'Compare A and B' }, btnA, btnB, btnStop));
    else {
      const go = how === 'file' && !noPair && RR && RR.buildAB ? ['Make the A/B', () => RR.buildAB(data.finding_id)]
        : how === 'tune' && RR && RR.openInTuneAlign ? ['Open in Tune & Align', (e) => RR.openInTuneAlign(data.finding_id, e.currentTarget)] : null;
      body.append(h('div.hx-ab-how', { 'data-made-by': how },
        h('span', null, {
          file: noPair ? 'This kind of repair has no before and after to play. Approve it and save a new version with the button at the top: your song stays as it is, and you hear the repair in the new one.' : 'HypnoDAW can repair this recording for you. Make the A/B first to hear it before and after.',
          song: 'HypnoDAW can do this for you. Approve it, then put it in your song with the button at the top to hear it. You can take it out again.',
          tune: 'Pitch and timing are fixed in Tune & Align, where you hear a take before you keep it.',
        }[how] || 'You do this one yourself: HypnoDAW does not change it for you.'),
        go && card.state === 'open' ? h('button.btn.sm', { type: 'button', onclick: go[1] }, go[0]) : null));
    }
    if (keep) body.append(keep);

    if (mem.heard) syncPlay(mem.playing || '');

    const changeBox = h('div.hx-ab-change', { hidden: !mem.changing });
    const startAmt = Number.isFinite(Number(data.amount)) ? Math.max(5, Math.min(100, Math.round(Number(data.amount)))) : 65;
    let curAmt = mem.amount || startAmt;
    const amtOut = h('span.hx-ab-amt-val.mono', null, curAmt + '%');
    const amtSlider = h('input.hx-ab-amt-slider', {
      type: 'range',
      min: '5',
      max: '100',
      step: '5',
      value: String(curAmt),
      'aria-label': 'Fix amount percentage',
      oninput: (e) => {
        curAmt = Math.max(5, Math.min(100, Math.round(Number(e.target.value) || 65)));
        mem.amount = curAmt;
        amtOut.textContent = curAmt + '%';
      },
    });
    const changeInp = h('input.hx-choice-other-in', {
      type: 'text',
      placeholder: 'How should it change? (e.g. half as much, warmer…)',
      'aria-label': 'Describe the change',
      oninput: () => { mem.note = changeInp.value; },
    });
    changeInp.value = mem.note || '';
    if (mem.input && document.activeElement === mem.input) {          /* typing goes on in the card that takes over */
      const at = mem.input.selectionStart;
      Promise.resolve().then(() => { changeInp.focus(); try { changeInp.setSelectionRange(at, at); } catch (_) {} });
    }
    mem.input = changeInp;
    const changeGo = h('button.btn.sm.hx-card-btn.pri', {
      type: 'button',
      onclick: () => {
        const v = (changeInp.value || '').trim();
        const payload = data.guided_review ? { amount: curAmt, note: v } : (v || (curAmt + '%'));
        safeAct(el, card, ctx, 'change', payload);
      },
    }, 'Apply change');
    changeInp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); changeGo.click(); } });
    changeBox.append(
      h('div.hx-ab-slider-row', null, h('span.hx-ab-amt-lbl', null, 'Amount'), amtSlider, amtOut),
      h('div.hx-ab-change-row', null, changeInp, changeGo));
    body.append(changeBox);
    el.append(body);

    const actions = Array.isArray(card.actions) && card.actions.length ? card.actions : [
      { id: 'approve', label: 'Approve', style: 'primary' },
      { id: 'skip', label: 'Skip', style: 'quiet' },
      { id: 'change', label: 'Change it', style: 'quiet' },
    ];
    const isOpen = card.state === 'open';
    const foot = h('div.hx-card-f');
    if (card.result) foot.append(h('span.hx-card-result', { role: 'status' }, card.result));
    if (isOpen) {
      const bar = h('div.hx-card-actions', { role: 'group', 'aria-label': 'A/B decision' });
      actions.forEach((act) => {
        const btn = h('button.' + actionBtnClass(act.style), {
          type: 'button',
          'data-card-action': act.id,
          onclick: () => {
            if (act.id === 'change' && changeBox.hidden) {
              changeBox.hidden = false;
              mem.changing = true;
              changeInp.focus();
              return;
            }
            safeAct(el, card, ctx, act.id, null);
          },
        }, act.label, act.key ? h('kbd.hx-card-kbd', null, act.key) : null);
        bar.append(btn);
      });
      foot.append(bar);
    }
    if (foot.childNodes.length) el.append(foot);
    return el;
  }

  /* ── 3. fixlist ── */
  function renderFixlist(card, ctx) {
    const el = cardShell(card, 'hx-card-fixlist');
    const data = card.data || {};
    const rows = Array.isArray(data.rows) ? data.rows : [];
    const isOpen = card.state === 'open';
    const body = h('div.hx-card-body');
    if (!rows.length) {
      body.append(h('p.hx-card-empty', null, 'No items in this list.'));
    } else {
      const list = h('div.hx-fix-rows', { role: 'list', 'aria-label': card.title || 'Fix list' });
      rows.forEach((r, idx) => {
        const st = r.state || 'open';
        const row = h('button.hx-fix-row.st-' + st, {
          type: 'button',
          role: 'listitem',
          disabled: !isOpen,
          'data-card-action': 'open',
          'data-fix-id': r.id,
          onclick: () => safeAct(el, card, ctx, 'open', r.id),
        },
          h('span.hx-fix-num.mono', null, String(idx + 1)),
          h('span.hx-fix-main', null,
            h('span.hx-fix-what', null, r.what || ''),
            r.where ? h('span.hx-fix-where', null, r.where) : null),
          r.sure ? h('span.hx-fix-sure', null, r.sure) : null,
          st ? h('span.hx-fix-st', null, st) : null);
        list.append(row);
      });
      body.append(list);
    }
    el.append(body);
    appendFooter(el, card, ctx);
    return el;
  }

  /* ── 4. job ── */
  function renderJob(card, ctx) {
    const el = cardShell(card, 'hx-card-job');
    const data = card.data || {};
    const pct = data.pct == null ? null : Math.max(0, Math.min(100, Math.round(Number(data.pct) || 0)));
    const body = h('div.hx-card-body');
    const bar = h('div.hx-job-bar' + (pct == null && card.state === 'open' ? '.indet' : ''), {
      role: 'progressbar',
      'aria-valuemin': '0',
      'aria-valuemax': '100',
      'aria-valuenow': pct == null ? '' : String(pct),
      'aria-label': card.title || 'Background task progress',
    }, h('i.hx-job-fill', { style: { width: (pct == null ? 35 : pct) + '%' } }));

    const metaBits = [];
    if (pct != null) metaBits.push(pct + '%');
    if (data.state === 'paused') metaBits.push('Paused');
    const eta = fmtEta(data.left);
    if (eta && card.state === 'open') metaBits.push(eta);
    if (data.note) metaBits.push(data.note);

    body.append(bar);
    if (metaBits.length) body.append(h('div.hx-job-meta', null, metaBits.join(' · ')));
    el.append(body);
    appendFooter(el, card, ctx);
    return el;
  }

  /* ── 5. file ── */
  function fmtSr(sr) {
    const n = Number(sr);
    if (!Number.isFinite(n) || n <= 0) return '';
    return n >= 1000 ? (Math.round((n / 1000) * 10) / 10) + ' kHz' : Math.round(n) + ' Hz';
  }

  function renderFile(card, ctx) {
    const el = cardShell(card, 'hx-card-file');
    const data = card.data || {};
    const body = h('div.hx-card-body');
    const canvas = h('canvas.hx-wave-canvas', {
      width: '280',
      height: '44',
      role: 'img',
      'aria-label': 'Waveform of ' + (data.name || 'audio file'),
    });
    drawWaveform(canvas, data.peaks, null, data.seconds || 0, -1);

    let playing = false;
    const playBtn = h('button.btn.sm.hx-wave-play', {
      type: 'button',
      'aria-pressed': 'false',
      'aria-label': 'Play ' + (data.name || 'audio file'),
      onclick: () => {
        if (playing) {
          if (ctx && typeof ctx.stopAudio === 'function') ctx.stopAudio(card);
          else stopLocalAudio();
          playing = false;
          playBtn.textContent = '▶ Play';
          playBtn.setAttribute('aria-pressed', 'false');
          return;
        }
        playViaHostOrAudio(ctx, data.url, null, card);
        playing = true;
        playBtn.textContent = '■ Stop';
        playBtn.setAttribute('aria-pressed', 'true');
      },
    }, '▶ Play');

    const lenBits = [];
    if (data.seconds != null) lenBits.push(fmtSec(data.seconds));
    if (data.sample_rate) lenBits.push(fmtSr(data.sample_rate));

    const metaRow = h('div.hx-file-meta');
    if (data.analysis_state === 'running') {
      metaRow.append(h('span.hx-file-pill', null, 'Measuring loudness & key…'));
    } else {
      if (data.lufs != null && Number.isFinite(Number(data.lufs))) {
        metaRow.append(h('span.hx-file-pill.mono', null, Number(data.lufs).toFixed(1) + ' LUFS'));
      }
      if (data.true_peak != null && Number.isFinite(Number(data.true_peak))) {
        metaRow.append(h('span.hx-file-pill.mono', null, Number(data.true_peak).toFixed(1) + ' dBTP'));
      }
      if (data.key) {
        metaRow.append(h('span.hx-file-pill', null, 'Key: ' + data.key));
      }
    }
    if (data.sent_to_listener) {
      metaRow.append(h('span.hx-file-pill.hx-file-listener-badge', { role: 'status' }, data.listener_label || 'sent to Listener'));
    } else if (data.attachment_id || data.analysis_state) {
      metaRow.append(h('span.hx-file-pill.local', null, 'Local only'));
    }

    body.append(
      h('div.hx-file-head', null,
        h('span.hx-file-name', null, data.name || card.title || 'Audio file'),
        lenBits.length ? h('span.hx-file-len.mono', null, lenBits.join(' · ')) : null,
        playBtn),
      canvas
    );
    if (metaRow.childNodes.length) body.append(metaRow);
    if (data.note) body.append(h('div.hx-file-note', null, '“' + data.note + '”'));
    const actions = (Array.isArray(card.actions) ? card.actions : []).filter((a) => usable(ctx, a.id));
    if (card.state === 'open' && data.prompt) {
      body.append(h('div.hx-file-prompt', null, !data.recommended_action || usable(ctx, data.recommended_action) ? data.prompt : 'What should we do with this file?'));
    }

    if (card.state === 'open' && data.needs_listener_consent) {
      body.append(h('div.hx-file-consent', { role: 'alert' },
        h('span', null, 'Send reduced mono copy to Listener?'),
        h('button.btn.sm.hx-card-btn.pri', {
          type: 'button',
          'data-card-action': 'listen',
          onclick: () => safeAct(el, card, ctx, 'listen', 'consent_confirmed'),
        }, 'Confirm send to Listener')));
    }

    el.append(body);
    appendFooter(el, card, ctx, actions);
    return el;
  }

  /* ── 6. slices ── */
  function renderSlices(card, ctx) {
    const el = cardShell(card, 'hx-card-slices');
    const data = card.data || {};
    const cuts = Array.isArray(data.cuts) ? data.cuts : [];
    const sec = Number(data.seconds) || 0;
    const body = h('div.hx-card-body');
    let activeSlice = -1;

    const canvas = h('canvas.hx-wave-canvas.clickable', {
      width: '280',
      height: '52',
      role: 'img',
      'aria-label': 'Waveform with ' + cuts.length + ' slice markers',
    });
    drawWaveform(canvas, data.peaks, cuts, sec, activeSlice);

    const playSlice = (idx) => {
      if (idx < 0 || idx >= cuts.length) return;
      activeSlice = idx;
      drawWaveform(canvas, data.peaks, cuts, sec, activeSlice);
      if (ctx && typeof ctx.playSlice === 'function') {
        ctx.playSlice(card, idx, { from: cuts[idx], to: idx + 1 < cuts.length ? cuts[idx + 1] : sec });
      } else if (data.url) {
        playViaHostOrAudio(ctx, data.url, { from: cuts[idx], to: idx + 1 < cuts.length ? cuts[idx + 1] : sec }, card);
      }
      const pills = body.querySelectorAll('.hx-slice-pill');
      pills.forEach((p, i) => p.classList.toggle('on', i === idx));
    };

    canvas.addEventListener('click', (e) => {
      if (!cuts.length || sec <= 0 || !canvas.getBoundingClientRect) return;
      const r = canvas.getBoundingClientRect();
      const t = Math.max(0, Math.min(1, (e.clientX - r.left) / Math.max(1, r.width))) * sec;
      let hit = 0;
      for (let i = 0; i < cuts.length; i++) if (cuts[i] <= t) hit = i;
      playSlice(hit);
    });

    const sliceStrip = h('div.hx-slice-strip', { role: 'group', 'aria-label': 'Audition individual slices' });
    const shownCount = Math.min(cuts.length, 16);
    for (let i = 0; i < shownCount; i++) {
      sliceStrip.append(h('button.hx-slice-pill', {
        type: 'button',
        'aria-label': 'Play slice ' + (i + 1) + ' at ' + fmtSec(cuts[i]),
        onclick: () => playSlice(i),
      }, String(i + 1)));
    }
    if (cuts.length > shownCount) {
      sliceStrip.append(h('span.hx-slice-more', null, '+' + (cuts.length - shownCount) + ' more'));
    }

    body.append(
      h('div.hx-file-head', null,
        h('span.hx-file-name', null, data.name || card.title || 'Slices'),
        h('span.hx-file-len.mono', null, cuts.length + ' slice' + (cuts.length === 1 ? '' : 's') + (sec > 0 ? ' · ' + fmtSec(sec) : ''))),
      canvas,
      sliceStrip
    );
    el.append(body);
    appendFooter(el, card, ctx);
    return el;
  }

  /* ── Unknown card fallback ── */
  function renderUnknown(card, ctx) {
    const el = cardShell(card, 'hx-card-unknown');
    appendFooter(el, card, ctx);
    return el;
  }

  function register(type, handlers) {
    if (!type || typeof type !== 'string' || !handlers || typeof handlers.render !== 'function') {
      throw new Error('HX.chatCards.register(type, {render, update?}) requires a type name and render function');
    }
    registry[type] = handlers;
  }

  function render(card, ctx) {
    forgetDrag(card);
    const entry = card && registry[card.card];
    const el = entry ? entry.render(card, ctx || {}) : renderUnknown(card || {}, ctx || {});
    if (el) bindCardDrag(el, card);
    if (el && el.addEventListener && card && Array.isArray(card.actions) && card.actions.some((a) => a.key)) {
      el.addEventListener('keydown', (e) => {
        if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
        const hit = card.actions.find((a) => a.key && a.key.toLowerCase() === String(e.key || '').toLowerCase());
        if (hit && card.state === 'open') {
          e.preventDefault();
          safeAct(el, card, ctx || {}, hit.id, null);
        }
      });
    }
    return el;
  }

  function update(el, card, ctx) {
    if (!el || !card) return render(card, ctx);
    forgetDrag(card);
    const entry = registry[card.card];
    if (entry && typeof entry.update === 'function') {
      entry.update(el, card, ctx || {});
      if (el.dataset) {
        el.dataset.cardRev = String(card.rev != null ? card.rev : 0);
        el.dataset.cardState = card.state || 'open';
      }
      return el;
    }
    const fresh = render(card, ctx);
    if (el.parentNode) el.parentNode.replaceChild(fresh, el);
    return fresh;
  }

  /* Built-in card registrations */
  register('choices', { render: renderChoices });
  register('ab', { render: renderAB });
  register('fixlist', { render: renderFixlist });
  register('job', { render: renderJob });
  register('file', { render: renderFile });
  register('slices', { render: renderSlices });

  HX.chatCards = {
    DRAG_TYPE,
    readDragPayload,
    cardDragPayload,
    register,
    render,
    update,
    has: (type) => !!registry[type],
    types: () => Object.keys(registry),
    stopLocalAudio,
    usePreviewVolume,
    nudgePreviewVolume,
    previewVolumeDb: () => previewDb,
  };
})();
