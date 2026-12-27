/* Hypnomix · the Assistant dock: a command palette and a chat in one input (⌘K).
   REAL, in the HypnoMix app with a model key set (Assistant tab) and the engine connected: the chat is the app's
   Assistant (hypnomix/app/chat.py, the same conversation as the Assistant tab). It reads the session through the
   engine's own tools and proposes every change as a card with Approve / Cancel; nothing changes until you approve.
   DEMO otherwise (no key, no engine, or opened outside the app): the replies are scripted below (intents → proposed
   changes). Those changes are real ops: they go through the same path as your own edits (mock, or MCP when
   connected), and nothing changes until you press Approve. Pending changes are drawn in violet wherever they appear. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const IS_MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent || '');
  const MOD = IS_MAC ? '⌘' : 'Ctrl+';
  const ALT_MOD = IS_MAC ? '⌥⌘' : 'Ctrl+Alt+';
  let titleBtnEl, root, headEl, feelSlot, body, input, pal, tagEl, modeEl, expandBtn, workingPill, voiceBtn, talkCtaBtn, speakBtn, voiceBar, voiceBarText, inputBoxEl, tab = 'chat', palItems = [], palIdx = 0, palOpen = false;
  let soloChatExpanded = false;
  let soloExpandCtx = '';   /* where it was opened: 'review' (the Review page) or 'short' (a short window on another view) */
  let awaitingReplyPopup = false;
  let lastSpokenRealId = 0;
  let uiActionsBootstrapped = false;
  const executedUiActionIds = Object.create(null);
  const quickAi = {
    checked: false,
    unconfigured: false,
    prevProvider: 'anthropic',
    clis: [],
    dismissed: false,
    forceOpen: false,
    busy: false,
    error: '',
    connectedMsg: '',
    listenEnabled: false,
  };
  const msgs = []; // { role, html | card }
  const cards = [];

  /* ── what's pending, for violet highlights elsewhere (zero-alloc fast path when idle) ── */
  function hasPendingCard() {
    for (let i = 0; i < cards.length; i++) {
      if (cards[i].state === 'pending') return true;
    }
    return false;
  }
  const pendingOps = () => {
    if (!hasPendingCard()) return [];
    const out = [];
    for (let i = 0; i < cards.length; i++) {
      if (cards[i].state === 'pending' && cards[i].ops) {
        for (let j = 0; j < cards[i].ops.length; j++) out.push(cards[i].ops[j]);
      }
    }
    return out;
  };
  HX.preview = {
    touches(tid, k) {
      if (!hasPendingCard()) return false;
      const m = { vol: 'fader', pan: 'pan', send: 'send' }[k];
      for (let i = 0; i < cards.length; i++) {
        if (cards[i].state !== 'pending') continue;
        const ops = cards[i].ops;
        for (let j = 0; j < ops.length; j++) if (ops[j].trackId === tid && ops[j].param === m) return true;
      }
      return false;
    },
    touchesDevice(tid, di) {
      if (!hasPendingCard()) return false;
      return pendingOps().some((o) => o.trackId === tid && ((o.param === 'devParam' && o.key[0] === di) || (o.param === 'devOn' && o.key === di)));
    },
    touchesParam(tid, di, pi) {
      if (!hasPendingCard()) return false;
      return pendingOps().some((o) => o.trackId === tid && o.param === 'devParam' && o.key[0] === di && o.key[1] === pi);
    },
    /* the value a pending change would set, or null (the mixer draws a dashed mark there) */
    target(tid, param) {
      if (!hasPendingCard()) return null;
      for (let i = 0; i < cards.length; i++) {
        if (cards[i].state !== 'pending') continue;
        const ops = cards[i].ops;
        for (let j = 0; j < ops.length; j++) if (ops[j].trackId === tid && ops[j].param === param) return ops[j].after;
      }
      return null;
    },
    clipGain(cid) {
      if (!hasPendingCard()) return null;
      for (let i = 0; i < cards.length; i++) {
        if (cards[i].state !== 'pending') continue;
        const ops = cards[i].ops;
        for (let j = 0; j < ops.length; j++) {
          if (ops[j].param === 'clipGain' && ops[j].key === cid) {
            const hit = HX.findClip(cid);
            return hit && hit.clip ? hit.clip.gainDb : null;
          }
        }
      }
      return null;
    },
  };

  HX.mountAssistant = function () {
    root = HX.$('#assistant');
    root.innerHTML = '';
    modeEl = h('span.as-mode', { hidden: true });
    tagEl = h('span.demo-tag', { hidden: true, 'data-info': 'Scripted demo replies. The edits they propose are real ops.' }, 'DEMO');
    let suppressTitleClickUntil = 0;
    const titleBtn = h('button.t.as-title-btn', {
      type: 'button',
      title: 'Click to expand / collapse Assistant prompts · drag header to float (' + ALT_MOD + 'A toggles)',
      'aria-label': 'Expand or collapse Assistant',
      'aria-expanded': 'false',
      'aria-controls': 'asBody',
      'data-info': 'Click to expand Assistant & show AI suggestion prompts (or drag top border up) · drag header to float',
      onclick: () => {
        if (performance && performance.now && performance.now() < suppressTitleClickUntil) return;
        const appEl = HX.$('#app');
        if (appEl && appEl.classList.contains('as-solo-compact') && HX.setSoloAssistantExpanded) {
          HX.setSoloAssistantExpanded(true);
          return;
        }
        if (isReviewCompactEligible() && soloChatExpanded && HX.setSoloAssistantExpanded) {
          HX.setSoloAssistantExpanded(false);
          return;
        }
        /* When floating or docked in a sidebar, clicking the header title should not minimize it out from under
           a drag or double-click-to-dock gesture (the dedicated − button minimizes). */
        if (appEl && (appEl.classList.contains('as-floating') || appEl.classList.contains('as-left-dock') || appEl.classList.contains('as-right-dock'))) return;
        HX.toggleDock && HX.toggleDock();
      },
    }, svg('M8 1.5l1.6 4.2 4.4.3-3.4 2.8 1.1 4.3L8 10.7l-3.7 2.4 1.1-4.3L2 6l4.4-.3z', true), h('span.as-title-txt', null, 'Assistant'));
    titleBtnEl = titleBtn;
    expandBtn = h('button.as-float-btn.as-expand-btn#asExpandBtn', {
      type: 'button',
      title: 'Show or collapse Assistant response drawer',
      'aria-label': 'Expand or collapse Assistant drawer',
      'aria-expanded': 'false',
      'aria-controls': 'asBody',
      'data-info': 'Expand or collapse the bottom Assistant response drawer',
      onclick: (e) => {
        e.stopPropagation();
        if (HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(!soloChatExpanded);
      },
    }, '▴');
    workingPill = h('span.as-working-pill', { hidden: true }, 'Thinking…');
    const floatBtn = h('button.as-float-btn#asFloatBtn', {
      type: 'button',
      title: 'Float or dock AI Assistant window — drag header anywhere',
      'aria-label': 'Float or dock AI Assistant window',
      'aria-pressed': 'false',
      'data-info': 'Float or dock AI Assistant window (drag header anywhere; double-click header to dock)',
      onclick: (e) => { e.stopPropagation(); HX.toggleAssistantFloat && HX.toggleAssistantFloat(); },
    }, '⤢');
    const dockBtn = h('button.as-float-btn#asDockBtn', {
      type: 'button',
      'aria-haspopup': 'menu',
      title: 'Chat position: left, right, bottom, or float',
      'aria-label': 'Chat position menu',
      'data-info': 'Move Assistant to left sidebar, right sidebar, bottom bar, or floating window (keyboard accessible)',
      onclick: (e) => { e.stopPropagation(); HX.chatDock && HX.chatDock.openMenu(dockBtn); },
    }, '⊞');
    const menuBtn = h('button.as-menu-btn#asMenuBtn', {
      type: 'button', 'aria-haspopup': 'menu',
      title: 'Assistant menu: Chat, Undo History, Engine Log, Float / Dock & Minimize',
      'data-info': 'Switch between AI Chat, Undo History, Engine Log, or float/dock Assistant window',
      onclick: (e) => {
        e.stopPropagation();
        if (!HX.openContextMenu) return;
        const r = menuBtn.getBoundingClientRect ? menuBtn.getBoundingClientRect() : { left: e.clientX, bottom: e.clientY };
        const curTab = tab || 'chat';
        const appEl = HX.$('#app');
        const isBot = !!(appEl && appEl.classList.contains('as-bottom-dock'));
        const isFloat = !!(appEl && appEl.classList.contains('as-floating'));
        const curDock = (HX.chatDock && HX.chatDock.getMode) ? HX.chatDock.getMode() : (isFloat ? 'float' : isBot ? 'bottom' : 'left');
        const showTh = !!(HX.chat && HX.chat.getShowThinking && HX.chat.getShowThinking());
        HX.openContextMenu(r.left, r.bottom + 4, [
          { header: R.on ? 'Assistant · Live' : 'Assistant · Demo' },
          { label: 'AI Chat', checked: curTab === 'chat', run: () => setTab('chat') },
          { label: 'New Chat (archive current)', run: () => startNewChat() },
          { label: 'Past Chats', checked: curTab === 'chats', run: () => setTab('chats') },
          { label: 'Memory & Tastes', checked: curTab === 'memory', run: () => setTab('memory') },
          { sep: true },
          { label: 'Show thinking', checked: showTh, run: () => { if (HX.chat && HX.chat.toggleThinking) HX.chat.toggleThinking(); if (tab === 'chat') renderBody(); } },
          { label: 'Undo History', checked: curTab === 'history', run: () => setTab('history') },
          { label: 'Engine Log', checked: curTab === 'log', run: () => setTab('log') },
          { sep: true },
          { label: (window.HXVoice && window.HXVoice.isListening()) ? 'Stop Voice Mode (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')' : 'Voice Mode — Talk to Assistant (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')', checked: !!(window.HXVoice && window.HXVoice.isListening()), run: () => toggleVoice() },
          { label: 'Voice: Auto-send when I pause', checked: !(window.HXVoice && window.HXVoice.isAutoSend) || window.HXVoice.isAutoSend(), run: () => { if (!window.HXVoice || !window.HXVoice.setAutoSend) return; const on = window.HXVoice.setAutoSend(!window.HXVoice.isAutoSend()); HX.toast && HX.toast(on ? 'Voice auto-send: on' : 'Voice review-before-send: on', 2200); } },
          { label: 'Voice: Hold-to-talk hotkey', checked: !(window.HXVoice && window.HXVoice.getPttMode) || window.HXVoice.getPttMode() === 'hold', run: () => { if (!window.HXVoice || !window.HXVoice.setPttMode) return; const nxt = window.HXVoice.setPttMode(window.HXVoice.getPttMode() === 'hold' ? 'toggle' : 'hold'); HX.toast && HX.toast('Push-to-talk: ' + (nxt === 'hold' ? 'hold to talk (tap toggles)' : 'tap to toggle'), 2200); } },
          { label: 'Voice: Duck playback while talking', checked: !(window.HXVoice && window.HXVoice.isDuckEnabled) || window.HXVoice.isDuckEnabled(), run: () => { if (!window.HXVoice || !window.HXVoice.setDuckEnabled) return; const on = window.HXVoice.setDuckEnabled(!window.HXVoice.isDuckEnabled()); HX.toast && HX.toast(on ? 'Playback ducking while talking: on' : 'Playback ducking while talking: off', 2200); } },
          { label: 'Read Replies Aloud', checked: !!(window.HXVoice && window.HXVoice.isSpeakEnabled()), run: () => toggleSpeak() },
          { label: 'Connect Free Google AI…', run: () => openQuickAiCard() },
          { sep: true },
          { label: 'Dock Left sidebar', checked: curDock === 'left', run: () => HX.chatDock ? HX.chatDock.setMode('left') : (HX.toggleAssistantBottomDock && HX.toggleAssistantBottomDock(false)) },
          { label: 'Dock Right sidebar', checked: curDock === 'right', run: () => HX.chatDock && HX.chatDock.setMode('right') },
          { label: 'Dock Bottom bar', checked: curDock === 'bottom', run: () => HX.chatDock ? HX.chatDock.setMode('bottom') : (HX.toggleAssistantBottomDock && HX.toggleAssistantBottomDock(true)) },
          { label: isFloat ? 'Dock window' : 'Float window', checked: isFloat, run: () => HX.toggleAssistantFloat && HX.toggleAssistantFloat() },
        ], 'Assistant menu');
      },
    }, 'Menu ▾');
    const speakSvg = () => svg('M2.5 6.2h2.6L8.8 3.2v9.6L5.1 9.8H2.5zM11.2 5.4c1 .9 1 4.3 0 5.2M13 3.7c1.9 2 1.9 6.6 0 8.6', false);
    const micSvg = () => svg('M8 2a2.2 2.2 0 0 1 2.2 2.2v3.6a2.2 2.2 0 0 1-4.4 0V4.2A2.2 2.2 0 0 1 8 2zM4.2 7.8a3.8 3.8 0 0 0 7.6 0M8 11.6v2.6M5.8 14.2h4.4', false);
    const clipSvg = () => svg('M13 7.3 7.9 12.4a3.1 3.1 0 0 1-4.4-4.4l5.4-5.4a2.1 2.1 0 0 1 3 3L6.6 10.9a1 1 0 0 1-1.5-1.5l4.7-4.7', false);
    function syncSpeakBtn() {
      if (!speakBtn) return;
      const on = !!(window.HXVoice && window.HXVoice.isSpeakEnabled());
      speakBtn.classList.toggle('on', on);
      speakBtn.setAttribute('aria-pressed', String(on));
      speakBtn.title = on ? 'Read Replies Aloud: ON (click to mute spoken replies)' : 'Read Replies Aloud: OFF (click to hear Assistant replies)';
    }
    function toggleSpeak() {
      if (!window.HXVoice) return;
      const on = window.HXVoice.setSpeakEnabled(!window.HXVoice.isSpeakEnabled());
      syncSpeakBtn();
      HX.toast && HX.toast(on ? 'Read Replies Aloud: on' : 'Read Replies Aloud: off', 2200);
    }
    function setVoiceUi(active, label) {
      if (voiceBtn) {
        voiceBtn.classList.toggle('listening', !!active);
        voiceBtn.setAttribute('aria-pressed', String(!!active));
        voiceBtn.title = active ? 'Listening… click to send/stop (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')' : 'Voice Mode: talk to AI Assistant (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')';
      }
      if (talkCtaBtn) {
        if (talkCtaBtn.classList) talkCtaBtn.classList.toggle('listening', !!active);
        if (talkCtaBtn.setAttribute) talkCtaBtn.setAttribute('aria-pressed', String(!!active));
        const lbl = talkCtaBtn.querySelector && talkCtaBtn.querySelector('.as-talk-lbl');
        if (lbl) lbl.textContent = active ? 'Listening…' : 'Talk to AI';
      }
      if (inputBoxEl) inputBoxEl.classList.toggle('listening', !!active);
      if (voiceBar) {
        voiceBar.hidden = !active;
        if (voiceBarText) voiceBarText.textContent = label || 'Listening… speak to the Assistant';
      }
    }
    function syncVoiceRecordGuard() {
      const blocked = !!(window.HXVoice && window.HXVoice.isBlockedByRecording && window.HXVoice.isBlockedByRecording());
      if (voiceBtn) {
        voiceBtn.disabled = blocked;
        voiceBtn.classList.toggle('disabled-rec', blocked);
        if (blocked) voiceBtn.title = window.HXVoice.recordBlockedMessage();
      }
      if (talkCtaBtn) {
        talkCtaBtn.disabled = blocked;
        if (talkCtaBtn.classList) talkCtaBtn.classList.toggle('disabled-rec', blocked);
      }
      if (blocked && window.HXVoice && window.HXVoice.isListening && window.HXVoice.isListening()) {
        window.HXVoice.stopIfRecording();
        setVoiceUi(false);
        HX.toast && HX.toast(window.HXVoice.recordBlockedMessage(), 3400);
      }
    }
    function handleAsVoiceCommand(parsed) {
      if (!parsed) return false;
      if (parsed.cmd === 'approve_highlight') {
        const hit = HX.chat && HX.chat.highlightApproveIn ? HX.chat.highlightApproveIn(root) : null;
        HX.toast && HX.toast(hit
          ? 'Approve highlighted — click Approve or press Enter to apply (voice never auto-applies)'
          : 'No open Approve button right now — voice never auto-applies changes', 3400);
        return true;
      }
      if (parsed.cmd === 'play_a' || parsed.cmd === 'play_b') {
        const side = parsed.cmd === 'play_a' ? 'a' : 'b';
        const btn = root && root.querySelector && root.querySelector('.hx-card-ab.hx-card-open [data-ab-side="' + side + '"]');
        if (btn) btn.click();
        else if (HX.abSwitch && typeof HX.abSwitch.set === 'function') HX.abSwitch.set(side.toUpperCase());
        HX.toast && HX.toast('Voice: ' + parsed.label, 1800);
        return true;
      }
      if (parsed.cmd === 'stop_playback') {
        if (HX.chatCards && HX.chatCards.stopLocalAudio) HX.chatCards.stopLocalAudio();
        if (typeof HX.stop === 'function') HX.stop();
        HX.toast && HX.toast('Voice: Stopped playback', 1800);
        return true;
      }
      if (parsed.cmd === 'skip') {
        const skipBtn = root && root.querySelector && root.querySelector('.hx-card-ab.hx-card-open [data-card-action="skip"]');
        if (skipBtn) skipBtn.click();
        HX.toast && HX.toast('Voice: Skipped', 1800);
        return true;
      }
      if (parsed.cmd === 'next') {
        const nextBtn = root && root.querySelector && root.querySelector('.hx-card-fixlist.hx-card-open .hx-fix-row:not(:disabled)');
        if (nextBtn) nextBtn.click();
        HX.toast && HX.toast('Voice: Next', 1800);
        return true;
      }
      if (parsed.cmd === 'louder' || parsed.cmd === 'softer') {
        const delta = Number(parsed.deltaDb) || (parsed.cmd === 'louder' ? 2 : -2);
        /* only what the chat plays: a word that was misheard must never move a fader of the song */
        if (HX.chatCards && HX.chatCards.nudgePreviewVolume) {
          const said = HX.chatCards.nudgePreviewVolume(delta);
          HX.toast && HX.toast('Voice: ' + said, 2600);
        }
        return true;
      }
      return false;
    }
    function toggleVoice(opts) {
      const guided = guidedChat(), guidedMic = guided && guided.querySelector && guided.querySelector('.hx-voice-btn');
      if (guidedMic) { guidedMic.click(); return; }          /* the words appear where the person is looking */
      if (!window.HXVoice) {
        HX.toast && HX.toast('Voice Mode script is not loaded.', 3000);
        return;
      }
      if (window.HXVoice.isListening()) {
        window.HXVoice.stop(false);
        setVoiceUi(false);
        return;
      }
      if (window.HXVoice.isBlockedByRecording && window.HXVoice.isBlockedByRecording()) {
        syncVoiceRecordGuard();
        HX.toast && HX.toast(window.HXVoice.recordBlockedMessage(), 3800);
        return;
      }
      const appEl = HX.$('#app');
      if (appEl && appEl.classList.contains('dock-min') && HX.toggleDock) HX.toggleDock();
      if (HX.showAssistantInClip) HX.showAssistantInClip();
      if (appEl && appEl.classList.contains('as-solo-compact') && HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(true);
      setTab('chat');
      let heard = false;                                    /* anything at all from the recognizer: it started, or said why not */
      const ok = window.HXVoice.start({
        forceDuck: !!(opts && opts.ptt),
        onStart: () => {
          heard = true;
          setVoiceUi(true, 'Listening… speak now (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')');
          if (input) input.placeholder = 'Listening… speak now';
        },
        onStatus: (msg) => {
          if (voiceBarText) voiceBarText.textContent = msg || ('Listening… speak now (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')');
        },
        onPartial: (txt) => {
          if (input) input.value = txt;
          if (voiceBarText) voiceBarText.textContent = 'Hearing: “' + txt + '”';
        },
        onFinal: (txt) => {
          setVoiceUi(false);
          const clean = String(txt || '').trim();
          if (input) input.placeholder = 'Ask, or type a command…';
          if (!clean) { if (input) input.value = ''; return; }
          const parsed = window.HXVoice.parseCommand ? window.HXVoice.parseCommand(clean) : null;
          if (parsed) {
            if (input) input.value = '';
            handleAsVoiceCommand(parsed);
            return;
          }
          const auto = !window.HXVoice.isAutoSend || window.HXVoice.isAutoSend();
          if (!auto) {
            if (input) { input.value = clean; input.focus(); }
            HX.toast && HX.toast('Review your transcript and press Enter to send.', 2800);
            return;
          }
          if (input) input.value = '';
          HX.assistantAsk(clean, { spoken: true });
        },
        onEnd: () => {
          heard = true;
          setVoiceUi(false);
          if (input) input.placeholder = 'Ask, or type a command…';
        },
        onError: (msg) => {
          heard = true;
          setVoiceUi(false);
          if (input) input.placeholder = 'Ask, or type a command…';
          HX.toast && HX.toast(msg, 5000);
        },
      });
      if (!ok) { setVoiceUi(false); return; }
      /* a browser that asks for the microphone says nothing until you answered: the click must not look as if it did nothing */
      setTimeout(() => { if (!heard && window.HXVoice.isListening()) setVoiceUi(true, 'Waiting for the microphone. If a question appears, choose Allow. Click the mic again to cancel.'); }, 700);
    }
    HX.toggleAssistantVoice = toggleVoice;
    HX.toggleAssistantSpeak = toggleSpeak;

    talkCtaBtn = h('button.as-float-btn.as-talk-cta#asTalkCta', {
      type: 'button',
      'aria-label': 'Talk to AI (Voice Mode · ' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')',
      'aria-pressed': 'false',
      title: 'Talk to AI Assistant — hold or tap ' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V'),
      'data-info': 'Talk to AI: hold or tap ' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ' to speak any question or command',
      onclick: (e) => { e.stopPropagation(); toggleVoice(); },
    }, micSvg(), h('span.as-talk-lbl', null, 'Talk to AI'), h('kbd.as-ptt-kbd', { 'data-ptt-hotkey': IS_MAC ? '⌥⇧V' : 'Alt+Shift+V' }, IS_MAC ? '⌥⇧V' : 'Alt+Shift+V'));

    speakBtn = h('button.as-float-btn.as-speak-btn#asSpeakBtn', {
      type: 'button',
      title: 'Read Replies Aloud: OFF (click to hear Assistant replies)',
      'aria-label': 'Toggle Read Replies Aloud',
      'aria-pressed': 'false',
      'data-info': 'Read AI Assistant replies aloud in Voice Mode (approvals still require a click)',
      onclick: (e) => { e.stopPropagation(); toggleSpeak(); },
    }, speakSvg());
    syncSpeakBtn();

    const minBtn = h('button.as-min-btn#asMinBtn', {
      type: 'button',
      title: 'Minimize Assistant (' + ALT_MOD + 'A)',
      'aria-label': 'Minimize Assistant',
      'data-info': 'Minimize AI Chat · ' + ALT_MOD + 'A brings it back',
      onclick: (e) => { e.stopPropagation(); HX.toggleDock && HX.toggleDock(); },
    }, '−');
    feelSlot = h('span.as-feel-slot#hxHumanFeelMount');                 // human_feel.js puts its pill here
    headEl = h('div.as-head', null, titleBtn, modeEl, tagEl, workingPill, feelSlot, talkCtaBtn, expandBtn, speakBtn, dockBtn, floatBtn, menuBtn, minBtn);
    root.append(headEl);
    if (HX.humanFeel && HX.humanFeel.mountPill) HX.humanFeel.mountPill(feelSlot);
    body = h('div.as-body');
    body.id = 'asBody';   /* what the drawer buttons' aria-controls names */
    if (body.addEventListener) body.addEventListener('scroll', noteScroll, { passive: true });
    if (typeof ResizeObserver === 'function') new ResizeObserver(() => keepPlace()).observe(body);
    root.append(body);
    pal = h('div.palette', { hidden: true });
    input = h('input', {
      placeholder: 'Ask, or type a command…',
      spellcheck: 'false',
      'data-info': 'Command palette + chat · ' + MOD + 'K · click mic or ' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ' for Voice Mode · ↑↓ choose · ⏎ run · Esc close',
      'aria-label': 'Ask the Assistant, or type a command',
      /* Tab only moves the cursor here: the drawer opens on a click, on typing or on Enter, not on a bare focus */
      oninput: () => {
        const appEl = HX.$('#app');
        if (appEl && appEl.classList.contains('as-solo-compact') && HX.setSoloAssistantExpanded) {
          HX.setSoloAssistantExpanded(true);
        }
      },
      onclick: () => {
        const appEl = HX.$('#app');
        if (appEl && appEl.classList.contains('as-solo-compact') && HX.setSoloAssistantExpanded) {
          HX.setSoloAssistantExpanded(true);
        }
      },
    });
    input.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      const appEl = HX.$('#app');
      if (appEl && appEl.classList.contains('as-solo-compact') && HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(true);
    });
    voiceBtn = h('button.as-voice-btn#asVoiceBtn', {
      type: 'button',
      'aria-label': 'Talk to AI Assistant (Voice Mode)',
      'aria-pressed': 'false',
      title: 'Voice Mode: talk to AI Assistant (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')',
      'data-info': 'Voice Mode: click and speak to the AI Assistant (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')',
      onclick: (e) => { e.stopPropagation(); toggleVoice(); },
    }, micSvg());
    voiceBarText = h('span', null, 'Listening… speak now');
    voiceBar = h('div.as-voice-bar#asVoiceBar', { hidden: true }, h('i.as-voice-dot'), voiceBarText);
    const asAttachInput = h('input', {
      type: 'file',
      multiple: true,
      accept: '.wav,.aif,.aiff,.flac,.mp3,.m4a,.ogg,.als,.rpp,.ardour,.mp4,.mov,.webm',
      hidden: true,
      'aria-hidden': 'true',
    });
    const asDropOverlay = h('div.hx-drop-overlay#asDropOverlay', { hidden: true, role: 'region', 'aria-label': 'Drop audio files into Assistant chat' },
      h('div.hx-drop-overlay-box', null,
        h('b', null, 'Drop audio files, a folder, or a set'),
        h('span', null, 'WAV, AIFF, FLAC, MP3, M4A, OGG · copies into assistant/attachments/ (originals untouched)')));
    async function handleAssistantDrop(payload) {
      if (!HX.chatDrop) return;
      const note = input ? String(input.value || '').trim() : '';
      HX.toast && HX.toast('Attaching dropped files…', 2000);
      const res = await HX.chatDrop.dropFilesAndPaths(payload, { note });
      if (res && res.ok && note && input) input.value = '';
      if (res && Array.isArray(res.errors) && res.errors.length) {
        HX.toast && HX.toast(res.errors[0], 5000);
      } else if (res && res.sets && res.sets.length && !res.attachments.length) {
        HX.toast && HX.toast('“' + res.sets[0].name + '” is a whole project: open it with File → Open Set….', 6000);
      }
      if (R.on) realPoll(false);
    }
    asAttachInput.addEventListener('change', () => {
      const fl = asAttachInput.files ? Array.from(asAttachInput.files) : [];
      asAttachInput.value = '';
      if (fl.length) handleAssistantDrop({ files: fl, paths: [] });
    });
    const asAttachBtn = h('button.as-voice-btn#asAttachBtn', {
      type: 'button',
      'aria-label': 'Attach audio or set…',
      title: 'Attach audio files, folder, or set…',
      'data-info': 'Attach audio files, a folder, or a set (or drag and drop anywhere on the chat)',
      onclick: (e) => { e.stopPropagation(); asAttachInput.click(); },
    }, clipSvg());
    let asDragDepth = 0;
    if (root.addEventListener) {
      root.addEventListener('dragenter', (e) => {
        if (!HX.chatDrop || !HX.chatDrop.hasFileDrag(e.dataTransfer)) return;
        e.preventDefault();
        asDragDepth++;
        asDropOverlay.hidden = false;
      });
      root.addEventListener('dragover', (e) => {
        if (!HX.chatDrop || !HX.chatDrop.hasFileDrag(e.dataTransfer)) return;
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
        asDropOverlay.hidden = false;
      });
      root.addEventListener('dragleave', () => {
        if (asDragDepth <= 0) return;
        asDragDepth = Math.max(0, asDragDepth - 1);
        if (asDragDepth === 0) asDropOverlay.hidden = true;
      });
      root.addEventListener('drop', (e) => {
        if (!HX.chatDrop || !HX.chatDrop.hasFileDrag(e.dataTransfer)) return;
        e.preventDefault();
        e.stopPropagation();
        asDragDepth = 0;
        asDropOverlay.hidden = true;
        HX.chatDrop.extractDropped(e.dataTransfer).then((payload) => {
          if ((payload.files && payload.files.length) || (payload.paths && payload.paths.length) || (payload.errors && payload.errors.length)) {
            handleAssistantDrop(payload);
          }
        });
      });
      root.addEventListener('paste', (e) => {
        const cd = e && e.clipboardData;
        if (!cd || !cd.files || !cd.files.length) return;
        e.preventDefault();
        handleAssistantDrop({ files: Array.from(cd.files), paths: [] });
      });
    }
    inputBoxEl = h('div.box', null, h('span.mode', null, '›'), asAttachBtn, input, voiceBtn, h('span.kbd', null, MOD + 'K'));
    const inputWrap = h('div.as-input', null, pal, voiceBar, inputBoxEl, asAttachInput);
    root.append(inputWrap, asDropOverlay);
    if (typeof HX.on === 'function') {
      HX.on('transport', syncVoiceRecordGuard);
      HX.on('param', syncVoiceRecordGuard);
    }
    syncVoiceRecordGuard();
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function' && !HX._voiceKeyBound) {
      HX._voiceKeyBound = true;
      const ptt = (window.HXVoice && window.HXVoice.createPttController)
        ? window.HXVoice.createPttController({
          onStart: (p) => HX.toggleAssistantVoice && HX.toggleAssistantVoice(p),
          onStop: () => { if (window.HXVoice && window.HXVoice.isListening()) window.HXVoice.stop(false); },
        })
        : null;
      window.addEventListener('keydown', (e) => {
        if (ptt) ptt.onKeyDown(e);
        else if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && (e.code === 'KeyV' || String(e.key || '').toLowerCase() === 'v')) {
          e.preventDefault();
          if (HX.toggleAssistantVoice) HX.toggleAssistantVoice();
        }
      });
      window.addEventListener('keyup', (e) => { if (ptt) ptt.onKeyUp(e); });
    }
    bindInput();
    setTag();
    /* the splitter between Library (above) and AI Chat (below): AI Chat ALWAYS defaults to the exact height of the
       bottom Devices/Clip bar unless the user explicitly resizes it (persisted in assistantUserH); double-click snaps back */
    const app = HX.$('#app'), col = HX.$('#sidecol') || root.parentElement;
    const getScale = () => (HX.getUiScaleValue ? HX.getUiScaleValue() : 1.50);
    const measureChromeH = (sel, fallback) => {
      const el = HX.$(sel);
      if (!el || !el.getBoundingClientRect) return fallback;
      if (typeof getComputedStyle === 'function' && getComputedStyle(el).display === 'none') return 0;
      const hv = el.getBoundingClientRect().height;
      return hv > 0 ? hv : fallback;
    };
    const measureBottomBarHeight = () => {
      const dev = HX.$('#devices');
      const devH = dev && dev.getBoundingClientRect ? Math.round(dev.getBoundingClientRect().height) : 0;
      if (devH >= 150) return devH;
      if (app && typeof getComputedStyle === 'function') {
        const raw = parseFloat(getComputedStyle(app).getPropertyValue('--bottom-h'));
        if (Number.isFinite(raw) && raw >= 150) return Math.round(raw);
      }
      const sc = getScale();
      return Math.round(Math.max(248, Math.min(340, 210 * sc)));
    };
    let isResizingAs = false;
    const clampAs = (v) => {
      const sc = getScale();
      const ch = (col && col.getBoundingClientRect && col.getBoundingClientRect().height) || (typeof window !== 'undefined' && window.innerHeight) || 720;
      const minH = Math.round(150 * Math.min(1.2, Math.max(0.85, sc)));
      const minLib = Math.max(121, Math.round(122 * Math.min(1.15, Math.max(0.85, sc))));
      const maxH = Math.max(minH, Math.floor(ch - minLib));
      return Math.round(Math.max(minH, Math.min(maxH, v)));
    };
    /* everything above the view: the top bar plus, in a DAW look-alike layout, its own toolbar and the tracks bar
       (the same sum as getBottomHeightBounds in app.js, so the two never drift) */
    const measureTopChromeH = (sc) => {
      const topBar = (app && app.classList.contains('top-min')) ? 0 : measureChromeH('.topbar', Math.round(66 * sc));
      const emu = HX.$('#emulatorToolbar'), logic = HX.$('#logicTracksBar');
      const emuH = (emu && !emu.hidden) ? measureChromeH('#emulatorToolbar', 0) : 0;
      const logicH = (logic && !logic.hidden) ? measureChromeH('#logicTracksBar', 0) : 0;
      return topBar + emuH + logicH;
    };
    const clampSoloH = (v) => {
      const sc = getScale();
      const vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
      const appH = measureChromeH('.appbar', Math.round(28 * sc));
      const topH = measureTopChromeH(sc);
      const stH = measureChromeH('footer.status', Math.round(28 * sc));
      const minH = Math.round(140 * Math.min(1.2, Math.max(0.85, sc)));
      const maxH = Math.max(minH, Math.floor(vh - appH - topH - stH - Math.round(180 * Math.min(1.15, sc))));
      return Math.round(Math.max(minH, Math.min(maxH, v)));
    };
    const fitDefaultHeight = () => {
      if (isResizingAs) return;
      if (!col || !app || app.classList.contains('as-bottom-dock') || app.classList.contains('as-floating')) return 0;
      const fitted = clampAs(measureBottomBarHeight());
      if (col.style && col.style.setProperty) col.style.setProperty('--as-default-h', fitted + 'px');
      return fitted;
    };
    const isBottomSolo = () => {
      if (!app || !app.classList.contains('as-bottom-dock') || app.classList.contains('as-floating')) return false;
      const view = (S.ui && S.ui.view) || '';
      return app.classList.contains('bottom-min') || view === 'review' || view === 'record' || view === 'dj';
    };
    const setAppVar = (name, val) => {
      if (!app || !app.style) return;
      if (typeof app.style.getPropertyValue === 'function' && app.style.getPropertyValue(name) === val) return;
      if (typeof app.style.setProperty === 'function') app.style.setProperty(name, val);
      else app.style[name] = val;
    };
    const rmAppVar = (name) => {
      if (!app || !app.style) return;
      if (typeof app.style.removeProperty === 'function') app.style.removeProperty(name);
      else delete app.style[name];
    };
    let bottomRow = null;
    const clampBotW = (w) => {
      const sc = getScale();
      const row = bottomRow || HX.$('#bottomRow');
      const rowW = (row && row.getBoundingClientRect && row.getBoundingClientRect().width)
        || (typeof window !== 'undefined' && window.innerWidth) || 1280;
      const minW = Math.round(240 * Math.min(1.2, Math.max(0.85, sc)));
      const minDevW = Math.round(260 * Math.min(1.15, Math.max(0.85, sc)));
      const maxW = Math.max(minW, Math.floor(rowW - minDevW));
      return Math.round(Math.max(minW, Math.min(maxW, w)));
    };
    const reclampDocked = () => {
      if (isResizingAs) return;
      if (!app) return;
      const savedAsVal = HX.prefs ? HX.prefs.get('assistantUserH', null) : null;
      if (savedAsVal != null && Number.isFinite(Number(savedAsVal)) && Number(savedAsVal) >= 100 && Number(savedAsVal) <= 1600) {
        setAppVar('--as-h', clampAs(Number(savedAsVal)) + 'px');
      }
      const savedSoloVal = HX.prefs ? HX.prefs.get('assistantSoloH', null) : null;
      if (savedSoloVal != null && Number.isFinite(Number(savedSoloVal)) && Number(savedSoloVal) >= 100 && Number(savedSoloVal) <= 1200) {
        setAppVar('--as-solo-h', clampSoloH(Number(savedSoloVal)) + 'px');
      }
      if (app.classList.contains('as-bottom-dock')) {
        const savedBotW = HX.prefs ? HX.prefs.get('assistantBotW', null) : null;
        if (savedBotW != null && Number.isFinite(Number(savedBotW)) && Number(savedBotW) >= 150 && Number(savedBotW) <= 1600) {
          setAppVar('--as-bot-w', clampBotW(Number(savedBotW)) + 'px');
        }
      }
    };
    let asRo = null;
    if (typeof ResizeObserver === 'function') {
      let asRoRaf = 0;
      asRo = new ResizeObserver(() => {
        if (isResizingAs || asRoRaf) return;
        const run = () => {
          asRoRaf = 0;
          if (isResizingAs) return;
          fitDefaultHeight();
          reclampDocked();
          fitHead();
        };
        if (typeof requestAnimationFrame === 'function') asRoRaf = requestAnimationFrame(run);
        else run();
      });
      if (col) asRo.observe(col);
      const dev = HX.$('#devices');
      if (dev) asRo.observe(dev);
      if (root) asRo.observe(root);
    }
    const savedAs = HX.prefs ? HX.prefs.get('assistantUserH', null) : null;
    if (savedAs && savedAs >= 150 && savedAs <= 1600) {
      setAppVar('--as-h', clampAs(savedAs) + 'px');
    } else {
      rmAppVar('--as-h');
    }
    const savedSoloH = HX.prefs ? HX.prefs.get('assistantSoloH', null) : null;
    if (savedSoloH && savedSoloH >= 140 && savedSoloH <= 1200) {
      setAppVar('--as-solo-h', clampSoloH(savedSoloH) + 'px');
    } else {
      rmAppVar('--as-solo-h');
    }
    const vResizer = h('div.as-resize', { title: 'Drag up or down to resize AI Chat · double-click: default height', role: 'separator', 'aria-orientation': 'horizontal' });
    const asPill = h('button.split-pill.split-pill-h', {
      type: 'button',
      'aria-label': 'Collapse or expand AI Chat',
      title: 'Collapse AI Chat',
      onpointerdown: (e) => { e.stopPropagation(); },
      ondblclick: (e) => { e.stopPropagation(); },
      onclick: (e) => { e.stopPropagation(); HX.toggleDock && HX.toggleDock(); },
    }, '⌄');
    vResizer.append(asPill);
    vResizer.ondblclick = (e) => {
      if (e && e.target && e.target.closest && e.target.closest('.split-pill')) return;
      if (app && app.classList.contains('as-bottom-dock')) {
        if (isBottomSolo()) {
          rmAppVar('--as-solo-h');
          HX.prefs && HX.prefs.set('assistantSoloH', null);
          if (isReviewCompactEligible()) {
            markSoloExpanded(!soloChatExpanded);
            syncSoloCompactState();
          }
        } else {
          rmAppVar('--bottom-h');
          HX.prefs && HX.prefs.set('bottomH', null);
          if (HX.clampBottomHeight) HX.clampBottomHeight();
        }
      } else {
        rmAppVar('--as-h');
        HX.prefs && HX.prefs.set('assistantUserH', null);
        fitDefaultHeight();
      }
      if (HX.arrange) HX.arrange.dirty = true;
    };
    vResizer.onpointerdown = (e) => {
      if (e.target && e.target.closest && e.target.closest('.split-pill')) return;
      if (e.button !== 0 || (app && app.classList.contains('as-floating'))) return;
      const solo = isBottomSolo();
      const botSplit = !!(app && app.classList.contains('as-bottom-dock') && !solo);
      e.preventDefault();
      e.stopPropagation();
      isResizingAs = true;
      vResizer.classList.add('dragging');
      try { if (vResizer.setPointerCapture && e.pointerId != null) vResizer.setPointerCapture(e.pointerId); } catch (_) {}
      if (typeof document !== 'undefined' && document && document.body && document.body.style) {
        document.body.style.webkitUserSelect = 'none';
        if (typeof document.body.style.setProperty === 'function') document.body.style.setProperty('-webkit-user-select', 'none');
        document.body.style.userSelect = 'none';
        document.body.style.cursor = 'row-resize';
      }
      const targetBox = (botSplit && (bottomRow || HX.$('#bottomRow'))) ? (bottomRow || HX.$('#bottomRow')) : root;
      const startY = e.clientY, startH = targetBox.getBoundingClientRect().height;
      let lastClamped = Math.round(startH);
      const inReview = isReviewCompactEligible();
      const move = (ev) => {
        const nextH = startH + (startY - ev.clientY);
        if (botSplit) {
          lastClamped = Math.round(HX.clampBottomHeight ? HX.clampBottomHeight(nextH) : Math.max(180, Math.min(560, nextH)));
          setAppVar('--bottom-h', lastClamped + 'px');
        } else if (solo) {
          if (inReview) {
            if (nextH < 68) {
              if (soloChatExpanded) {
                markSoloExpanded(false);
                syncSoloCompactState();
              }
              return;
            }
            if (!soloChatExpanded) {
              markSoloExpanded(true);
              syncSoloCompactState();
            }
          }
          lastClamped = clampSoloH(nextH);
          setAppVar('--as-solo-h', lastClamped + 'px');
        } else {
          lastClamped = clampAs(nextH);
          setAppVar('--as-h', lastClamped + 'px');
        }
        if (HX.arrange) HX.arrange.dirty = true;
      };
      const up = (ev) => {
        const pid = (ev && ev.pointerId != null) ? ev.pointerId : e.pointerId;
        try { if (vResizer.releasePointerCapture && pid != null) vResizer.releasePointerCapture(pid); } catch (_) {}
        if (typeof document !== 'undefined' && document && document.body && document.body.style) {
          document.body.style.webkitUserSelect = '';
          if (typeof document.body.style.removeProperty === 'function') document.body.style.removeProperty('-webkit-user-select');
          document.body.style.userSelect = '';
          document.body.style.cursor = '';
        }
        vResizer.classList.remove('dragging');
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        if (HX.prefs && !(inReview && !soloChatExpanded) && lastClamped >= 140) {
          HX.prefs.set(botSplit ? 'bottomH' : (solo ? 'assistantSoloH' : 'assistantUserH'), lastClamped);
        }
        if (botSplit) {
          HX.autoFitActiveView && HX.autoFitActiveView();
          HX.reflowToolbars && HX.reflowToolbars();
        }
        isResizingAs = false;
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
      window.addEventListener('pointercancel', up);
    };
    root.append(vResizer);

    /* Right-edge horizontal resize handle used when AI Chat is aligned with the bottom Devices bar */
    const wResizer = h('div.as-w-resize', { title: 'Drag right or left to widen AI Chat across the bottom bar · double-click: default width', role: 'separator', 'aria-orientation': 'vertical' });
    wResizer.ondblclick = () => { rmAppVar('--as-bot-w'); HX.prefs && HX.prefs.set('assistantBotW', null); };
    wResizer.onpointerdown = (e) => {
      if (e.button !== 0 || !app || !app.classList.contains('as-bottom-dock') || app.classList.contains('as-floating')) return;
      e.preventDefault();
      e.stopPropagation();
      isResizingAs = true;
      wResizer.classList.add('dragging');
      try { if (wResizer.setPointerCapture && e.pointerId != null) wResizer.setPointerCapture(e.pointerId); } catch (_) {}
      if (typeof document !== 'undefined' && document && document.body && document.body.style) {
        document.body.style.webkitUserSelect = 'none';
        if (typeof document.body.style.setProperty === 'function') document.body.style.setProperty('-webkit-user-select', 'none');
        document.body.style.userSelect = 'none';
        document.body.style.cursor = 'col-resize';
      }
      const startX = e.clientX, startW = root.getBoundingClientRect().width;
      let lastClampedW = clampBotW(startW);
      const move = (ev) => {
        lastClampedW = clampBotW(startW + (ev.clientX - startX));
        setAppVar('--as-bot-w', lastClampedW + 'px');
        if (HX.arrange) HX.arrange.dirty = true;
      };
      const up = (ev) => {
        const pid = (ev && ev.pointerId != null) ? ev.pointerId : e.pointerId;
        try { if (wResizer.releasePointerCapture && pid != null) wResizer.releasePointerCapture(pid); } catch (_) {}
        if (typeof document !== 'undefined' && document && document.body && document.body.style) {
          document.body.style.webkitUserSelect = '';
          if (typeof document.body.style.removeProperty === 'function') document.body.style.removeProperty('-webkit-user-select');
          document.body.style.userSelect = '';
          document.body.style.cursor = '';
        }
        wResizer.classList.remove('dragging');
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        setAppVar('--as-bot-w', lastClampedW + 'px');
        if (HX.prefs) HX.prefs.set('assistantBotW', lastClampedW);
        isResizingAs = false;
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
      window.addEventListener('pointercancel', up);
    };
    root.append(wResizer);

    /* Floating window rect, header drag & 4-edge + SE corner resize across ALL 6 views */
    const floatMinDims = () => {
      const sc = getScale();
      return {
        minW: Math.round(280 * Math.min(1.25, Math.max(0.85, sc))),
        minH: Math.round(200 * Math.min(1.25, Math.max(0.85, sc))),
      };
    };
    const floatMinY = () => {
      const sc = getScale();
      return Math.max(28, Math.round(measureChromeH('.appbar', Math.round(28 * sc)) + 4));
    };
    const clampFloatRect = (rect) => {
      const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
      const vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
      const { minW, minH } = floatMinDims();
      const topFloor = floatMinY();
      const bottomPad = 12;
      const maxW = Math.max(minW, vw - 12);
      const maxH = Math.max(minH, vh - topFloor - bottomPad);
      const numOr = (val, fb) => {
        if (val == null || val === '') return fb;
        const n = Number(val);
        return Number.isFinite(n) ? n : fb;
      };
      const w = Math.round(Math.max(minW, Math.min(maxW, numOr(rect && rect.w, 400))));
      const hVal = Math.round(Math.max(minH, Math.min(maxH, numOr(rect && rect.h, 380))));
      const x = Math.round(Math.max(6, Math.min(Math.max(6, vw - w - 6), numOr(rect && rect.x, Math.round((vw - w) / 2)))));
      const maxY = Math.max(topFloor, vh - hVal - bottomPad);
      const y = Math.round(Math.max(topFloor, Math.min(maxY, numOr(rect && rect.y, Math.round((vh - hVal) / 2)))));
      return { x, y, w, h: hVal };
    };
    let floatRect = clampFloatRect((HX.prefs && HX.prefs.get('asFloatRect', null)) || {
      x: Math.max(24, ((typeof window !== 'undefined' && window.innerWidth) || 1280) - 430),
      y: Math.max(88, ((typeof window !== 'undefined' && window.innerHeight) || 800) - 460),
      w: 400,
      h: 380,
    });
    const applyFloatRect = (rect) => {
      floatRect = clampFloatRect(rect);
      if (!root.style) return;
      root.style.left = floatRect.x + 'px';
      root.style.top = floatRect.y + 'px';
      root.style.width = floatRect.w + 'px';
      root.style.height = floatRect.h + 'px';
    };
    const clearFloatRectStyle = () => {
      if (!root.style) return;
      root.style.left = '';
      root.style.top = '';
      root.style.width = '';
      root.style.height = '';
    };
    const saveFloatRect = () => {
      if (HX.prefs) HX.prefs.set('asFloatRect', { x: floatRect.x, y: floatRect.y, w: floatRect.w, h: floatRect.h });
    };

    const dockBackToContainer = () => {
      if (!app || !col) return;
      if (app.classList.contains('as-bottom-dock') && bottomRow) {
        const hd = bottomRow.querySelector('.dev-resize');
        const dev = HX.$('#devices');
        if (dev && hd) bottomRow.append(root, dev, hd);
        else bottomRow.prepend(root);
      } else {
        col.append(root);
      }
    };

    const setFloating = (on, opts) => {
      if (!app) return;
      const want = !!on;
      const o = opts || {};
      if (want) {
        if (!o.rect && !app.classList.contains('as-floating')) {
          const curR = root.getBoundingClientRect ? root.getBoundingClientRect() : null;
          if (curR && curR.width >= 200 && curR.height >= 150) {
            floatRect = clampFloatRect({
              x: curR.left,
              y: curR.top,
              w: Math.max(320, Math.min(540, curR.width)),
              h: Math.max(260, Math.min(520, curR.height)),
            });
          }
        } else if (o.rect) {
          floatRect = clampFloatRect(o.rect);
        }
        app.classList.remove('dock-min', 'as-clip-hide', 'as-view-hide');
        if (HX.prefs && !o.skipSave) HX.prefs.set('dockMin', false);
        app.classList.add('as-floating');
        app.append(root);
        applyFloatRect(floatRect);
      } else {
        app.classList.remove('as-floating');
        clearFloatRectStyle();
        dockBackToContainer();
        fitDefaultHeight();
        reclampDocked();
      }
      if (floatBtn) {
        floatBtn.classList.toggle('on', want);
        floatBtn.setAttribute('aria-pressed', String(want));
        floatBtn.textContent = want ? '↙' : '⤢';
        floatBtn.title = want ? 'Dock AI Assistant window back to layout (or double-click header)' : 'Float or dock AI Assistant window — drag header anywhere';
      }
      if (!o.skipSave && HX.prefs) HX.prefs.set('asFloating', want);
      if (HX.syncPanelToggles) HX.syncPanelToggles();
      if (HX.arrange) HX.arrange.dirty = true;
    };
    HX.toggleAssistantFloat = (force, opts) => {
      if (HX.chatDock && HX.chatDock.toggleFloat) return HX.chatDock.toggleFloat(force, opts);
      return setFloating(typeof force === 'boolean' ? force : !(app && app.classList.contains('as-floating')), opts);
    };

    /* Header pointer drag: drags when floating, OR auto-undocks into floating window when dragged > 7px from ANY dock.
       Dragging near left, right or bottom edge lights up a drop zone and snaps in on release without timeline flicker. */
    headEl.ondblclick = (e) => {
      if (e.target && e.target.closest && e.target.closest('#asTalkCta, #asExpandBtn, #asSpeakBtn, #asDockBtn, #asFloatBtn, #asMenuBtn, #asMinBtn')) return;
      if (HX.chatDock && HX.chatDock.toggleFloat) {
        const next = HX.chatDock.toggleFloat();
        HX.toast && HX.toast(next === 'float' ? 'Assistant floating' : ('Assistant docked ' + next), 1400);
        return;
      }
      if (app && app.classList.contains('as-floating')) {
        setFloating(false);
        HX.toast && HX.toast('Assistant docked', 1400);
      }
    };
    headEl.onpointerdown = (e) => {
      if (isResizingAs) return;
      if (e.button !== 0) return;
      if (e.target && e.target.closest && e.target.closest('#asTalkCta, #asExpandBtn, #asSpeakBtn, #asDockBtn, #asFloatBtn, #asMenuBtn, #asMinBtn, .as-resize, .as-w-resize, .as-side-resize, .as-float-resize, input, select')) return;
      if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
      const startX = e.clientX, startY = e.clientY;
      const wasFloating = !!(app && app.classList.contains('as-floating'));
      const curR = root.getBoundingClientRect ? root.getBoundingClientRect() : { left: floatRect.x, top: floatRect.y, width: floatRect.w, height: floatRect.h };
      if (!wasFloating && (startY - curR.top) < 8) return;
      const initW = wasFloating ? floatRect.w : Math.max(320, Math.min(540, Math.round(curR.width || 400)));
      const initH = wasFloating ? floatRect.h : Math.max(260, Math.min(520, Math.round(curR.height || 360)));
      const relX = curR.width > 0 ? Math.max(0, Math.min(1, (startX - curR.left) / curR.width)) : 0.5;
      const relY = Math.max(8, Math.min(28, startY - curR.top));
      let baseX = wasFloating ? floatRect.x : Math.round(startX - relX * initW);
      let baseY = wasFloating ? floatRect.y : Math.round(startY - relY);
      let dragging = false;

      const move = (ev) => {
        const dx = ev.clientX - startX, dy = ev.clientY - startY;
        if (!dragging) {
          if (Math.hypot(dx, dy) <= 7) return;
          dragging = true;
          headEl.classList.add('dragging');
          if (app) app.classList.add('as-dragging');
          if (!wasFloating) {
            if (HX.chatDock && HX.chatDock.setMode) {
              HX.chatDock.setMode('float', { rect: { x: baseX, y: baseY, w: initW, h: initH }, skipSave: false, deferLayout: true });
            } else {
              setFloating(true, { rect: { x: baseX, y: baseY, w: initW, h: initH }, skipSave: false });
            }
          }
        }
        applyFloatRect({ x: baseX + dx, y: baseY + dy, w: floatRect.w, h: floatRect.h });
        if (HX.chatDock && HX.chatDock.onDragMove) HX.chatDock.onDragMove(ev.clientX, ev.clientY);
      };
      const up = (ev) => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        headEl.classList.remove('dragging');
        if (app) app.classList.remove('as-dragging');
        if (dragging) {
          if (performance && performance.now) suppressTitleClickUntil = performance.now() + 180;
          const snapped = HX.chatDock && HX.chatDock.onDragEnd ? HX.chatDock.onDragEnd(ev.clientX, ev.clientY) : '';
          if (!snapped) saveFloatRect();
          if (HX.arrange) HX.arrange.dirty = true;
        }
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
      window.addEventListener('pointercancel', up);
    };

    /* 4-edge & bottom-right corner resize handles for floating Assistant window */
    [
      ['se', 'nwse-resize'],
      ['e', 'ew-resize'],
      ['s', 'ns-resize'],
      ['n', 'ns-resize'],
      ['w', 'ew-resize'],
    ].forEach(([edge, cur]) => {
      const rh = h('div.as-float-resize.as-float-resize-' + edge, { 'aria-hidden': 'true' });
      rh.onpointerdown = (e) => {
        if (e.button !== 0 || !app || !app.classList.contains('as-floating')) return;
        e.preventDefault();
        e.stopPropagation();
        isResizingAs = true;
        try { if (rh.setPointerCapture && e.pointerId != null) rh.setPointerCapture(e.pointerId); } catch (_) {}
        if (typeof document !== 'undefined' && document && document.body && document.body.style) {
          document.body.style.webkitUserSelect = 'none';
          if (typeof document.body.style.setProperty === 'function') document.body.style.setProperty('-webkit-user-select', 'none');
          document.body.style.userSelect = 'none';
          document.body.style.cursor = cur || '';
        }
        const startX = e.clientX, startY = e.clientY;
        const r0 = Object.assign({}, floatRect);
        const rightEdge = r0.x + r0.w;
        const bottomEdge = r0.y + r0.h;
        const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
        const vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
        const { minW, minH } = floatMinDims();
        const topFloor = floatMinY();
        const move = (ev) => {
          const dx = ev.clientX - startX, dy = ev.clientY - startY;
          let { x, y, w, h: hv } = r0;
          if (edge.includes('e')) w = Math.round(Math.max(minW, Math.min(vw - r0.x - 6, r0.w + dx)));
          if (edge.includes('s')) hv = Math.round(Math.max(minH, Math.min(vh - r0.y - 12, r0.h + dy)));
          if (edge.includes('w')) {
            x = Math.round(Math.max(6, Math.min(rightEdge - minW, r0.x + dx)));
            w = Math.round(rightEdge - x);
          }
          if (edge.includes('n')) {
            y = Math.round(Math.max(topFloor, Math.min(bottomEdge - minH, r0.y + dy)));
            hv = Math.round(bottomEdge - y);
          }
          floatRect = { x, y, w, h: hv };
          if (root.style) {
            root.style.left = x + 'px';
            root.style.top = y + 'px';
            root.style.width = w + 'px';
            root.style.height = hv + 'px';
          }
        };
        const up = (ev) => {
          const pid = (ev && ev.pointerId != null) ? ev.pointerId : e.pointerId;
          try { if (rh.releasePointerCapture && pid != null) rh.releasePointerCapture(pid); } catch (_) {}
          if (typeof document !== 'undefined' && document && document.body && document.body.style) {
            document.body.style.webkitUserSelect = '';
            if (typeof document.body.style.removeProperty === 'function') document.body.style.removeProperty('-webkit-user-select');
            document.body.style.userSelect = '';
            document.body.style.cursor = '';
          }
          window.removeEventListener('pointermove', move);
          window.removeEventListener('pointerup', up);
          window.removeEventListener('pointercancel', up);
          saveFloatRect();
          isResizingAs = false;
        };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
        window.addEventListener('pointercancel', up);
      };
      root.append(rh);
    });

    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('resize', () => {
        if (isResizingAs) return;
        if (app && app.classList.contains('as-floating')) applyFloatRect(floatRect);
        else reclampDocked();
      });
    }

    const setBottomDock = (on, skipSave) => {
      const want = !!on;
      const dev = HX.$('#devices');
      if (!dev || !col) return;
      if (app && app.classList.contains('as-floating')) setFloating(false, { skipSave: true });
      if (want) {
        if (!bottomRow) {
          bottomRow = h('div.bottom-row#bottomRow');
          app.insertBefore(bottomRow, dev);
          if (asRo) asRo.observe(bottomRow);
        }
        if (!skipSave && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
        if (!skipSave && app.classList.contains('dock-min') && HX.toggleDock) HX.toggleDock();
        const hd = dev.querySelector('.dev-resize');
        bottomRow.append(root, dev);
        if (hd) bottomRow.append(hd);
        app.classList.add('as-bottom-dock');
        const savedW = HX.prefs ? HX.prefs.get('assistantBotW', null) : null;
        if (savedW && savedW >= 150 && savedW <= 1600) setAppVar('--as-bot-w', clampBotW(savedW) + 'px');
      } else {
        app.classList.remove('as-bottom-dock');
        if (bottomRow) {
          if (asRo && asRo.unobserve) asRo.unobserve(bottomRow);
          const hd = bottomRow.querySelector('.dev-resize');
          if (hd) dev.append(hd);
          app.insertBefore(dev, bottomRow);
          col.append(root);
          bottomRow.remove();
          bottomRow = null;
        }
        fitDefaultHeight();
        reclampDocked();
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => { fitDefaultHeight(); reclampDocked(); });
      }
      if (!skipSave && HX.prefs) HX.prefs.set('asBottomDock', want);
      syncSoloCompactState();
      if (HX.arrange) HX.arrange.dirty = true;
    };
    HX.toggleAssistantBottomDock = (force, skipSave) => {
      const want = typeof force === 'boolean' ? force : !app.classList.contains('as-bottom-dock');
      if (HX.chatDock && HX.chatDock.setMode) {
        return HX.chatDock.setMode(want ? 'bottom' : 'left', { skipSave: !!skipSave });
      }
      return setBottomDock(want, !!skipSave);
    };
    const initDockMode = (HX.chatDock && HX.chatDock.attach)
      ? HX.chatDock.attach({ app, root, col, headEl, floatBtn, setFloating, setBottomDock })
      : null;
    let userForcedChatInClip = false;
    let userForcedChatInView = false;
    /* A short window (small screen, big zoom) has no room for the open Assistant under the view:
       its usual height would leave the view a sliver and draw the Assistant over it. Then it folds
       to the one-line bar, as on the Review page, and opens on a click, a reply or a drag. */
    const soloTooShort = () => {
      if (!isBottomSolo()) return false;
      const sc = getScale();
      const vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
      const appH = measureChromeH('.appbar', Math.round(28 * sc));
      const topH = measureTopChromeH(sc);
      const stH = measureChromeH('footer.status', Math.round(28 * sc));
      const soloH = Math.max(148, Math.min(190, 120 * sc));
      const keepView = Math.round(180 * Math.min(1.15, sc));
      return vh - appH - topH - stH - soloH < keepView;
    };
    const isReviewCompactEligible = () => {
      if (!app || !app.classList.contains('as-bottom-dock') || app.classList.contains('as-floating') || app.classList.contains('dock-min')) return false;
      const view = (S.ui && S.ui.view) || (app.dataset && app.dataset.view) || '';
      return view === 'review' || soloTooShort();
    };
    /* Remember where the user opened the Assistant. An open Assistant stays open on that page in that window only:
       when the window grows tall again, or the user goes to another page, the next short view starts folded. */
    const soloCtxNow = () => (((S.ui && S.ui.view) || (app && app.dataset && app.dataset.view) || '') === 'review' ? 'review' : 'short');
    function markSoloExpanded(on) {
      soloChatExpanded = !!on;
      soloExpandCtx = soloChatExpanded ? soloCtxNow() : '';
    }
    function syncSoloCompactState() {
      if (!app || !root) return;
      const inReviewBot = isReviewCompactEligible();
      if (soloChatExpanded && (!inReviewBot || soloExpandCtx !== soloCtxNow())) markSoloExpanded(false);
      const compact = inReviewBot && !soloChatExpanded && tab === 'chat';
      app.classList.toggle('as-solo-compact', compact);
      root.classList.toggle('as-compact-bar', compact);
      if (expandBtn) {
        expandBtn.hidden = !inReviewBot;
        expandBtn.textContent = soloChatExpanded ? '▾' : '▴';
        expandBtn.setAttribute('aria-expanded', String(!!soloChatExpanded));
      }
      if (titleBtnEl) titleBtnEl.setAttribute('aria-expanded', String(!compact));
      if (workingPill) workingPill.hidden = !(compact && (awaitingReplyPopup || R.busy));
      if (HX.arrange) HX.arrange.dirty = true;
    }
    HX._syncAssistantCompact = syncSoloCompactState;
    if (typeof window !== 'undefined' && window.addEventListener) {
      let compactRaf = 0;
      window.addEventListener('resize', () => {
        if (compactRaf || typeof requestAnimationFrame !== 'function') return;
        compactRaf = requestAnimationFrame(() => { compactRaf = 0; syncSoloCompactState(); });
      });
    }
    HX.setSoloAssistantExpanded = (on) => {
      markSoloExpanded(on);
      if (!soloChatExpanded) awaitingReplyPopup = false;
      syncSoloCompactState();
      if (soloChatExpanded && body) body.scrollTop = body.scrollHeight;
    };
    const syncClipChatVisibility = () => {
      if (app && app.classList.contains('as-floating')) {
        app.classList.remove('as-view-hide', 'as-clip-hide', 'as-solo-compact');
        root.classList.remove('as-compact-bar');
        if (expandBtn) expandBtn.hidden = true;
        if (HX.syncPanelToggles) HX.syncPanelToggles();
        return;
      }
      const view = (S.ui && S.ui.view) || '';
      const hideForView = view === 'record' || view === 'dj' || view === 'looper';
      if (!hideForView) userForcedChatInView = false;
      app.classList.toggle('as-view-hide', hideForView && !userForcedChatInView);

      const inClip = !!(S.ui && S.ui.bottom === 'clip');
      if (!inClip) userForcedChatInClip = false;
      const shouldHideClip = inClip && app.classList.contains('as-bottom-dock') && !userForcedChatInClip;
      app.classList.toggle('as-clip-hide', shouldHideClip);
      syncSoloCompactState();
      if (HX.syncPanelToggles) HX.syncPanelToggles();
    };
    HX.showAssistantInClip = () => {
      userForcedChatInClip = true;
      userForcedChatInView = true;
      app.classList.remove('as-clip-hide');
      app.classList.remove('as-view-hide');
      if (HX.syncPanelToggles) HX.syncPanelToggles();
    };
    if (HX.on) {
      HX.on('scale', () => {
        const run = () => {
          fitDefaultHeight();
          reclampDocked();
          if (app && app.classList.contains('as-floating')) applyFloatRect(floatRect);
          syncSoloCompactState();   /* a new UI zoom changes how much room the view has */
        };
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run);
        else run();
      });
      HX.on('bottom', syncClipChatVisibility);
      HX.on('view', syncClipChatVisibility);
    }
    const sb = HX.$('#btnShowBottom'); if (sb) sb.onclick = () => HX.toggleBottom();
    const sd = HX.$('#btnShowDock'); if (sd) sd.onclick = () => HX.toggleDock();   /* the way back after Hide (⌥⌘A does the same) */
    /* a Hear it left by an earlier copy of this page (a reload) is put back now, not only when its heartbeat runs out */
    if (HX.api.inApp) HX.api.post('/api/chat/preview', { end: true, why: 'the page was opened' }).catch(() => {});
    window.addEventListener('pagehide', () => { if (PV.id && HX.api.inApp) HX.api.post('/api/chat/preview', { id: PV.id, end: true, why: 'the page closed' }).catch(() => {}); });
    ai('<b>' + HX.esc(S.session.name) + '</b> · ' + S.session.tracks.length + ' tracks, ' + S.session.tempo + ' BPM. ' + PROMISE_HTML + ' Ask me how to find anything or tell me what to open:', starterChips());
    greeting = msgs[msgs.length - 1];
    greeting.intro = true;
    renderBody();
    const rafFit = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    rafFit(() => {
      fitDefaultHeight();
      if (HX.chatDock && HX.chatDock.setMode && initDockMode) {
        HX.chatDock.setMode(initDockMode, { skipSave: true });
      } else {
        const wantBot = HX.prefs ? HX.prefs.get('asBottomDock', true) : true;
        if (wantBot !== false) setBottomDock(true, true);
        if (HX.prefs && HX.prefs.get('asFloating', false) === true) setFloating(true, { skipSave: true });
      }
      reclampDocked();
      syncClipChatVisibility();
    });
  };
  /* The Human Feel pill gives way first: it shows only while the title and every button beside it still fit
     (it is always in Tools too, and Review's one-line bar never shows it) */
  function fitHead() {
    if (!feelSlot || !headEl || !(headEl.clientWidth > 0)) return;
    feelSlot.hidden = false;
    const title = headEl.querySelector('.as-title-btn');
    feelSlot.hidden = headEl.scrollWidth > headEl.clientWidth + 1 || !!(title && title.scrollWidth > title.clientWidth + 1);
  }
  function svg(d, fill) { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 16 16'); s.setAttribute('width', '13'); s.setAttribute('height', '13'); s.setAttribute('aria-hidden', 'true'); s.innerHTML = '<path d="' + d + '" fill="' + (fill ? 'currentColor' : 'none') + '" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round"/>'; return s; }
  let memState = { loading: false, data: null, err: '' };
  let memDraft = '';                          /* the note being typed survives a redraw of the tab */
  /* one click, one request: a second click while the first is on its way does nothing; a refusal is said in words */
  async function memAct(btn, body, failWords) {
    if (!HX.api || !HX.api.inApp || (btn && btn.disabled)) return false;
    const label = btn && btn.getAttribute('aria-label'), had = btn && document.activeElement === btn;
    if (btn) btn.disabled = true;
    try { await HX.api.post('/api/chat/memory', body); await refreshMemory(); }
    catch (e) { if (btn) btn.disabled = false; HX.toast && HX.toast(failWords + ': ' + ((e && e.message) || e), 3600); return false; }
    if (had && tab === 'memory') {                        /* the list was drawn again: the keyboard stays where it was */
      const all = [...document.querySelectorAll('.as-mem [aria-label]')];
      const again = all.find((x) => x.getAttribute('aria-label') === label) || all[0];
      if (again) again.focus();
    }
    return true;
  }
  let chatsState = { loading: false, data: null, err: '' };

  async function refreshMemory() {
    if (!HX.api || !HX.api.inApp) { memState = { loading: false, data: { global: [], projects: {}, taste_summary: [] }, err: '' }; if (tab === 'memory') renderBody(); return; }
    memState.loading = true; memState.err = '';
    if (tab === 'memory') renderBody();
    try {
      memState.data = await HX.api.get('/api/chat/memory');
    } catch (e) {
      memState.err = (e && e.message) ? e.message : 'Could not load memory';
    }
    memState.loading = false;
    if (tab === 'memory') renderBody();
  }

  async function refreshChats() {
    if (!HX.api || !HX.api.inApp) { chatsState = { loading: false, data: { current_id: '', chats: [] }, err: '' }; if (tab === 'chats') renderBody(); return; }
    chatsState.loading = true; chatsState.err = '';
    if (tab === 'chats') renderBody();
    try {
      chatsState.data = await HX.api.get('/api/chat/history');
    } catch (e) {
      chatsState.err = (e && e.message) ? e.message : 'Could not load past chats';
    }
    chatsState.loading = false;
    if (tab === 'chats') renderBody();
  }

  let newChatBusy = false;                    /* a double click starts one new chat, not two */
  async function startNewChat() {
    if (!HX.api || !HX.api.inApp) { msgs.length = 0; setTab('chat'); return; }
    if (newChatBusy) return;
    newChatBusy = true;
    try {
      await HX.api.post('/api/chat/reset', {});
      R.total = 0; R.items = [];
      setTab('chat');
      realPoll(true);
      HX.toast && HX.toast('Started a new chat (previous chat saved to Past Chats)', 2400);
    } catch (e) {
      HX.toast && HX.toast('Could not start a new chat: ' + ((e && e.message) || e), 3200);
    } finally {
      newChatBusy = false;
    }
  }

  function setTab(t) {
    tab = t;
    if (modeEl) {
      modeEl.textContent = t === 'history' ? 'History' : t === 'log' ? 'Log' : t === 'memory' ? 'Memory' : t === 'chats' ? 'Chats' : '';
      modeEl.hidden = t === 'chat';
    }
    if (t !== 'chat' && HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(true);
    else if (HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(soloChatExpanded);
    HX.syncPanelToggles && HX.syncPanelToggles();
    if (t === 'memory') refreshMemory();
    else if (t === 'chats') refreshChats();
    else renderBody();
  }
  HX.getAssistantTab = () => tab;
  HX.setAssistantTab = (t) => setTab(t);
  HX.showHistory = () => {
    const app = HX.$('#app');
    if (guidedChat() && HX.chatDock && HX.chatDock.setMode) HX.chatDock.setMode('float', { skipSave: true });   /* guided Review shows the conversation only */
    if (app.classList.contains('dock-min')) {
      app.classList.remove('dock-min');
      HX.prefs && HX.prefs.set('dockMin', false);
      HX.arrange.dirty = true;
    }
    setTab('history');
  };
  HX.on('history', () => { if (tab === 'history') renderBody(); });
  function fitAfterBottomChange() {
    const raf = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    raf(() => {
      if (S.ui && S.ui.view === 'arrange' && HX.zoomFit) HX.zoomFit({ vertical: true });
      HX.arrange && (HX.arrange.dirty = true);
    });
  }
  HX.toggleBottom = () => { const on = HX.$('#app').classList.toggle('bottom-min'); if (S.ui && S.ui.view === 'mixer') { HX.prefs.set('mixerBottomOpen', !on); } else { HX.prefs.set('bottomMin', !!on); } HX.arrange.dirty = true; HX._syncAssistantCompact && HX._syncAssistantCompact(); HX.syncPanelToggles && HX.syncPanelToggles(); fitAfterBottomChange(); };   /* the Devices / Clip panel at the bottom */
  /* Guided Review shows this same conversation beside the song. The dock under it stays closed there (opening it only
     gave an empty strip along the bottom): whoever asks for the Assistant gets that chat. */
  function guidedChat() {
    const a = HX.$('#app');
    if (!a || !a.classList || !a.classList.contains('review-guided-full') || a.classList.contains('as-floating')) return null;
    return HX.$('#grChatHost') || null;
  }
  HX.focusGuidedChat = () => {
    const host = guidedChat();
    const box = host && host.querySelector && host.querySelector('.hx-chat-input');
    if (!box) return false;
    box.focus();
    return true;
  };
  HX.toggleDock = () => { if (guidedChat()) { HX.$('#app').classList.add('dock-min'); return; } const on = HX.$('#app').classList.toggle('dock-min'); HX.prefs.set('dockMin', !!on); HX.arrange.dirty = true; HX._syncAssistantCompact && HX._syncAssistantCompact(); HX.syncPanelToggles && HX.syncPanelToggles(); fitAfterBottomChange(); };

  /* ── messages ── */
  function sys(text) { msgs.push({ role: 'sys', html: HX.esc(text) }); }
  function me(text) { msgs.push({ role: 'me', html: HX.esc(text) }); }
  let greeting = null, announced = '';   /* the demo greeting (dropped once the engine is connected) and the session name last announced */
  function ai(html, chips, reads) { msgs.push({ role: 'ai', html, chips, reads }); }
  /* The conversation follows new replies only while you are at the bottom of it. Scrolled up to read something, it
     stays where you are (a reply in progress used to pull it back down several times a second) and a small button
     offers the way back. Your own message, and a change of tab, always go to the newest line. */
  let stick = true, shownTab = null, toLatest = false;
  const NEAR_BOTTOM = 48;
  /* Where the conversation ends. The suggestions stand below the last answer: in a low chat (the bar at the bottom) they
     would push it out of sight, so there the end is the end of the answer, and they are one turn of the wheel below. */
  function endPlace() {
    const end = body.scrollHeight - body.clientHeight;
    if (!body.querySelector || !body.getBoundingClientRect) return end;
    /* the newest thing is a card that asks you something ("What should we do with this file?"): a low panel begins at its
       question, not at its last button. Answered, its last line says what came of it: that one is in sight then */
    const ask = newestCard();
    if (ask && ask.getBoundingClientRect().height > 0) {
      const top = ask.getBoundingClientRect().top - (body.getBoundingClientRect().top - body.scrollTop) - 4;
      if (ask.matches('.hx-card-open') && ask.getBoundingClientRect().height + 8 > body.clientHeight) return Math.max(0, Math.min(end, top));
      return Math.max(0, Math.min(end, top + ask.getBoundingClientRect().height + 8 - body.clientHeight));
    }
    const mine = body.querySelectorAll('.msg.me'), tip = body.querySelector('.as-quick-prompts, .as-next');
    if (!mine.length || !tip || tip.closest('.msg')) return end;
    const zero = body.getBoundingClientRect().top - body.scrollTop;
    const turn = mine[mine.length - 1].getBoundingClientRect().top - zero, tips = tip.getBoundingClientRect().top - zero;
    return tips <= turn || body.scrollHeight - turn <= body.clientHeight ? end : Math.max(0, Math.min(end, tips - body.clientHeight));
  }
  function newestCard() {
    let el = body.lastElementChild;
    while (el && el.matches && el.matches('.as-quick-prompts, .as-next, .chips, .as-jump-latest')) el = el.previousElementSibling;
    return el && el.matches && el.matches('.hx-card-open, .hx-card-file, .hx-card-choices, [data-card-type="slices"]') ? el : null;
  }
  function noteScroll() {
    if (!body || !(body.clientHeight > 0)) return;          /* hidden (minimized): its scroll place means nothing */
    stick = endPlace() - body.scrollTop < NEAR_BOTTOM;
    placeTop = body.scrollTop;
    if (stick) { const j = body.querySelector && body.querySelector('.as-jump-latest'); if (j) j.remove(); }
  }
  /* A view with a chat of its own (Review) hides this one, and a hidden list forgets its place: back in sight, it stands
     where you left it. A chat that gets narrower or moves to another edge stays at its newest line, too. */
  let placeTop = 0, placeH = 0;
  function keepPlace(moved) {
    if (!body || tab !== 'chat') return;
    const h0 = body.clientHeight, back = (moved === true || !placeH) && h0 > 0;
    placeH = h0;
    if (!(h0 > 0)) return;
    if (stick) body.scrollTop = endPlace();
    else if (back) body.scrollTop = placeTop;
  }
  if (typeof HX.on === 'function') HX.on('chat-dock', () => keepPlace(true));      /* another edge: the list was moved in the page and begins at its top */
  function settleScroll(was, follow) {
    if (follow) { stick = true; body.scrollTop = endPlace(); return; }
    body.append(h('button.btn.sm.as-jump-latest', { type: 'button', 'aria-label': 'Jump to the latest message',
      style: { position: 'sticky', bottom: '4px', display: 'block', margin: '6px auto 0', zIndex: '2' },
      onclick: () => { toLatest = true; renderBody(); } }, '↓ Latest'));
    body.scrollTop = was;
  }
  const cardCameAfter = Object.create(null);   /* id of something the app put here -> how many messages were there when it came */
  /* what the app itself puts in the chat, and needs no AI for: its cards, a question that waits for a yes (what the Listener
     would be sent), how that ended, and its notes. Everything said to or by an AI stays out, and so does what came before it */
  function appItems() {
    let from = 0;
    R.items.forEach((it, i) => { if (it && (it.kind === 'user' || it.kind === 'assistant')) from = i + 1; });
    return R.items.filter((it, i) => it && !it.gone && (it.kind === 'card' ? !!HX.chatCards : i >= from && ['ask', 'note', 'error', 'tool'].includes(it.kind)));
  }
  function appItem(it) {
    if (it.kind === 'card') return appCard(it);
    if (it.kind === 'ask') return realCard(it);
    if (it.kind === 'tool') return realToolRow(it);
    if (it.kind === 'error') return h('div.hx-msg.hx-msg-err', { role: 'alert' }, it.text);
    return h('div.msg.sys', null, it.text, it.notes_to ? h('button.btn.sm.taste-go', { type: 'button', onclick: () => setTab('memory') }, 'Memory & Tastes') : null);
  }
  function renderBody() {
    if (!body) return;
    const was = +body.scrollTop || 0;
    const follow = toLatest || stick || shownTab !== tab;
    const sameTab = shownTab === tab;
    toLatest = false; shownTab = tab;
    const appEl = document.getElementById && document.getElementById('app');
    if (appEl && appEl.classList) {
      const newest = R.items[R.items.length - 1];
      appEl.classList.toggle('as-asking', !!(tab === 'chat' && R.pending));
      appEl.classList.toggle('as-card-asks', tab !== 'chat' || !!(HX.chatCards && newest && newest.kind === 'card' && !newest.gone && newest.state === 'open' && ['file', 'choices', 'slices'].includes(newest.card)));
    }
    body.innerHTML = '';
    if (!sameTab) body.scrollTop = 0;                       /* another tab begins at its top, not where the last one stood */
    if (tab === 'chat' && R.on) { renderReal(); settleScroll(was, follow); return; }
    if (tab === 'history') {
      if (HX.renderHistory) HX.renderHistory(body);
      if (sameTab && was > 0) body.scrollTop = was;         /* a new undo step does not send the list back to its top */
      return;
    }
    if (tab === 'memory') {
      const wrap = h('div.as-mem', { style: { padding: '8px', display: 'flex', flexDirection: 'column', gap: '8px' } });
      wrap.append(h('div.msg.sys', null, 'Your AI remembers tastes, mixing preferences, and project notes locally across all sessions and projects.'));
      const addInput = h('input', { type: 'text', 'aria-label': 'A taste or preference to remember', value: memDraft, oninput: (ev) => { memDraft = ev.target.value; }, placeholder: 'Add a taste or preference (e.g. Warm analog low end, subtle vocal tuning)…', style: { flex: '1', minWidth: '0', padding: '5px 8px', borderRadius: '6px', border: '1px solid var(--line)', background: 'var(--bg2)', color: 'var(--tx0, #f2eee6)', fontSize: 'var(--fs-xs)' } });
      const addBtn = h('button.btn.sm.pri', {
        type: 'button',
        onclick: async () => {
          const val = (addInput.value || '').trim();
          if (!val || !HX.api || !HX.api.inApp) return;
          addBtn.disabled = true;
          try {
            await HX.api.post('/api/chat/memory', { action: 'add', text: val, category: 'preference', project: '' });
            addInput.value = ''; memDraft = '';
            await refreshMemory();
          } catch (e) {
            HX.toast && HX.toast('Could not save memory: ' + ((e && e.message) || e), 3000);
          }
          addBtn.disabled = false;
        },
      }, 'Save');
      addInput.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); addBtn.click(); } });
      wrap.append(h('div', { style: { display: 'flex', gap: '6px' } }, addInput, addBtn));
      if (memState.loading && !memState.data) {
        wrap.append(h('div.msg.sys', null, 'Loading memory…'));
      } else if (memState.err) {
        wrap.append(h('div.msg.sys', null, memState.err));
      } else if (memState.data) {
        const glob = Array.isArray(memState.data.global) ? memState.data.global : [];
        const projs = (memState.data.projects && typeof memState.data.projects === 'object') ? memState.data.projects : {};
        const taste = Array.isArray(memState.data.taste_summary) ? memState.data.taste_summary : [];
        const props = Array.isArray(memState.data.proposals) ? memState.data.proposals : [];
        if (props.length) {
          /* what the Assistant asked to remember: nothing is kept until you say so */
          wrap.append(h('div.taste-head', null, 'Waiting for your OK'));
          props.forEach((pr) => {
            wrap.append(h('div.as-mem-prop.taste-row', null,
              h('span', null, (pr.source === 'agent' ? 'Another program suggests: ' : '') + (pr.project ? pr.project + ': ' : '') + (pr.text || '') + (pr.reason ? ' (' + pr.reason + ')' : '')),
              h('button.btn.sm.pri', { type: 'button', 'aria-label': 'Remember: ' + (pr.text || ''),
                onclick: (ev) => memAct(ev.currentTarget, { action: 'approve_proposal', id: pr.id }, 'Could not save it') }, 'Remember'),
              h('button.btn.sm.ghost', { type: 'button', 'aria-label': 'Don\'t remember: ' + (pr.text || ''), title: 'Don\'t remember this',
                onclick: (ev) => memAct(ev.currentTarget, { action: 'dismiss_proposal', id: pr.id }, 'Could not dismiss it') }, '×')));
          });
        }
        if (HX.tasteLessons) wrap.append(...HX.tasteLessons(memState.data, memAct));
        if (glob.length) {
          wrap.append(h('div.taste-head', null, 'Saved Tastes & Preferences'));
          glob.forEach((m) => wrap.append(HX.tasteNote(m, '[' + (m.category || 'general') + '] ' + (m.text || ''), memAct, renderBody)));
        } else {
          wrap.append(h('div.msg.sys', null, 'No custom preferences saved yet. Tell the AI your tastes in chat or add one above.'));
        }
        const projKeys = Object.keys(projs);
        if (projKeys.length) {
          wrap.append(h('div.taste-head', null, 'Project Notes'));
          projKeys.forEach((pk) => {
            (projs[pk] || []).forEach((m) => wrap.append(HX.tasteNote(m, pk + ': ' + (m.text || ''), memAct, renderBody, pk)));
          });
        }
        if (taste.length) {
          wrap.append(h('div.taste-head', null, 'What the app learned about your taste'));
          taste.forEach((line) => wrap.append(h('div.taste-row', null, h('span', null, line))));
        }
        if (HX.tasteRecord) wrap.append(...HX.tasteRecord(memState.data, memAct).filter(Boolean));
      }
      body.append(wrap);
      return;
    }
    if (tab === 'chats') {
      const wrap = h('div.as-chats', { style: { padding: '8px', display: 'flex', flexDirection: 'column', gap: '8px' } });
      wrap.append(h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '6px' } },
        h('span', { style: { fontSize: '11.5px', fontWeight: '600', opacity: '0.8' } }, 'Saved Conversations'),
        h('button.btn.sm.pri', { type: 'button', onclick: () => startNewChat() }, '+ New Chat')));
      if (chatsState.loading) {
        wrap.append(h('div.msg.sys', null, 'Loading past chats…'));
      } else if (chatsState.err) {
        wrap.append(h('div.msg.sys', null, chatsState.err));
      } else if (chatsState.data) {
        const list = Array.isArray(chatsState.data.chats) ? chatsState.data.chats : [];
        const curId = chatsState.data.current_id || '';
        if (!list.length) {
          wrap.append(h('div.msg.sys', null, 'No archived chats yet. Your conversations are saved automatically when you start a new chat.'));
        } else {
          list.forEach((c) => {
            const isCur = c.id === curId;
            wrap.append(h('div', { style: { display: 'flex', flexDirection: 'column', gap: '4px', padding: '7px 8px', borderRadius: '6px', background: 'var(--bg2)', border: isCur ? '1px solid var(--ai)' : '1px solid transparent' } },
              h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px' } },
                h('span', { style: { flex: '1', minWidth: '0', fontSize: '12px', fontWeight: '600', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' } }, c.title || 'Untitled chat'),
                isCur ? h('span', { style: { fontSize: '10.5px', color: 'var(--ai)', fontWeight: '600' } }, 'Active')
                  : h('button.btn.sm', {
                    type: 'button',
                    'aria-label': 'Open the chat: ' + (c.title || 'Untitled chat'),
                    onclick: async (ev) => {
                      const btn = ev.currentTarget;
                      if (btn.disabled) return;
                      btn.disabled = true;
                      try {
                        await HX.api.post('/api/chat/load', { id: c.id });
                        R.total = 0; R.items = [];
                        setTab('chat');
                        realPoll(true);
                      } catch (e) {
                        btn.disabled = false;
                        HX.toast && HX.toast('Could not open chat: ' + ((e && e.message) || e), 3000);
                      }
                    },
                  }, 'Open'),
                !isCur ? h('button.btn.sm.ghost', {
                  type: 'button', title: 'Delete archived chat', 'aria-label': 'Delete the chat: ' + (c.title || 'Untitled chat'),
                  onclick: async (ev) => {
                    const btn = ev.currentTarget;
                    if (btn.disabled) return;
                    btn.disabled = true;
                    try { await HX.api.post('/api/chat/delete', { id: c.id }); await refreshChats(); }
                    catch (e) { btn.disabled = false; HX.toast && HX.toast('Could not delete the chat: ' + ((e && e.message) || e), 3600); }
                  },
                }, '×') : null),
              h('div', { style: { fontSize: '11px', opacity: '0.7' } },
                (c.project ? c.project + ' · ' : '') + (c.message_count || 0) + ' msg' + ((c.message_count || 0) === 1 ? '' : 's'))));
          });
        }
      }
      body.append(wrap);
      return;
    }
    if (tab === 'log') {
      const log = h('div.log');
      if (!S.log.length) log.append(h('div.msg.sys', null, 'No engine calls yet. Press Space, move a fader, or approve a change.'));
      S.log.slice(-200).forEach((r) => log.append(h('div.row', null, h('span.ts', null, r.ts), h('span.src.' + r.src, null, r.src === 'mcp' ? 'MCP' : r.src === 'err' ? 'ERR' : 'mock'), h('span.body', null, r.text))));
      body.append(log);
    } else {
      if (shouldShowQuickAiCard()) body.append(buildQuickAiCard());
      if (quickAi.connectedMsg) body.append(buildQuickAiSuccessBanner());
      /* the app puts its own cards and questions here too, and they need no AI: without one they would be waiting unseen.
         Each stays where it came, so an answer that comes later is below it */
      const cards = appItems(), keyOf = (it) => it.id || it.kind + ':' + R.items.indexOf(it);
      cards.forEach((it) => { if (!(keyOf(it) in cardCameAfter)) cardCameAfter[keyOf(it)] = msgs.length; });
      const cardsAfter = (n) => cards.forEach((it) => { if (Math.min(cardCameAfter[keyOf(it)], msgs.length) === n) body.append(appItem(it)); });
      cardsAfter(0);
      msgs.forEach((m, i) => { body.append(m.card ? cardEl(m.card) : msgEl(m)); cardsAfter(i + 1); });
      const last = msgs[msgs.length - 1];
      if (last && !last.intro && !last.typing && !lastPending()) placeNextSteps(body);
    }
    settleScroll(was, follow);
  }
  /* ── next steps ──
     Up to three things worth doing now, read from the session itself: what is on the tracks, what is selected and
     what changed since the last milestone. Each opens its tool directly; none changes a take by itself, and one you
     have used makes room for the next. */
  const PROMISE_HTML = '<span class="as-promise">AI molds around your human feel — your takes are never overwritten.</span>';
  const nextUsed = new Set();
  let milestoneAt = 0, nextFor = '';
  function nextSteps() {
    const s = S.session;
    if (!s || !Array.isArray(s.tracks)) return [];
    const tool = (id, arg) => () => { if (HX.studioTools && HX.studioTools[id]) return HX.studioTools[id](arg); return null; };
    const roleOf = (t) => (typeof HX.classifyTrackRole === 'function' ? HX.classifyTrackRole(t) : 'other');
    const played = s.tracks.filter((t) => t && !t.isMaster && !t.isReturn && !t.isGroup && Array.isArray(t.clips) && t.clips.length);
    const audio = (t) => t.clips.some((c) => c && c.kind === 'audio');
    const byRole = (r) => played.filter((t) => roleOf(t) === r);
    const sel = S.ui && S.ui.trackId ? played.find((t) => t.id === S.ui.trackId) : null;
    const selRole = sel ? roleOf(sel) : '';
    const out = [];
    const add = (id, label, title, score, run) => { if (!nextUsed.has(id)) out.push({ id, label, title, score, run }); };
    if (!played.length) {
      add('record', 'Record your first take', 'Adds an audio track, ready for your first take', 90, () => HX.addTrack && HX.addTrack('audio'));
      add('import', 'Bring in a song or stems', 'Choose an audio file to add to this session', 80, async () => {
        const p = HX.pickPath ? await HX.pickPath('audio') : '';
        if (p && HX.importAudio) await HX.importAudio([p]);
      });
      if (HX.hypnoJam && HX.hypnoJam.canPlay && HX.hypnoJam.canPlay()) add('jam', 'Jam with an AI bandmate', 'Opens HypnoJam: it listens and follows your tempo', 75, () => HX.openHypnoJam && HX.openHypnoJam());
      add('beat', 'Make a beat', 'Opens Groove Drummer: pick a style, hear it, then add it as a drum track', 70, () => HX.openGrooveDrummer && HX.openGrooveDrummer());
      return out.slice(0, 3);
    }
    const drums = byRole('drums'), bass = byRole('bass'), guitar = byRole('guitar').filter(audio), vox = byRole('vox').filter(audio);
    const split = s.tracks.some((t) => t && t.stemMode === 'drum_explode');
    if (guitar.length) add('tone', 'Tone-match guitar amp', 'Shape ' + guitar[0].name + ' with an amp, or match a tone you love', selRole === 'guitar' ? 100 : 60, tool('ampStudio'));
    if (drums.some(audio) && !split) add('explode', 'Explode drum stems', 'Splits ' + drums.find(audio).name + ' into kick, snare, hats and more on new tracks', selRole === 'drums' ? 100 : 70, tool('deepStems', 'drums'));
    if (drums.length || bass.length) add('bass', bass.length ? 'Match bass to my groove' : 'Add bass to my groove', 'Writes bass takes that follow your timing, on new take lanes', selRole === 'bass' ? 100 : (bass.length ? 65 : 85), tool('matchPart', 'bass'));
    else add('drums', 'Add drums to my groove', 'Writes drum takes that follow your timing, on new take lanes', 85, tool('matchPart', 'drums'));
    /* never first: it needs a voice converter that many computers do not have */
    if (vox.length && selRole === 'vox') add('voice', 'Hear this in another voice', 'Opens Voice Convert: your phrasing leads, on a new track', 45, tool('voiceConvert'));
    /* without an AI the view's own suggestions are not shown, and this one needs none */
    const picked = !R.on && sel && S.ui.clipId ? sel.clips.find((c) => c && c.id === S.ui.clipId && c.kind === 'audio') : null;
    if (picked && HX.sliceSampler && HX.chatSuggest && HX.chatSuggest.hasTool('slice_to_sampler')) {
      add('slice', 'Make a sampler instrument from slices', 'Cuts ' + (picked.name || 'this clip') + ' into slices you can play. You hear them before anything is added.', 80, () => HX.sliceSampler.run({ track: sel, clip: picked }));
    }
    const edits = ((S.history && S.history.length) || 0) - milestoneAt;
    if (edits > 0) out.push({ id: 'milestone', label: 'Save Time Travel milestone', title: 'Keeps this moment so you can come back to it', score: 75 + Math.min(20, edits * 2), run: async () => {
      const at = (S.history && S.history.length) || 0;
      const r = HX.studioTools ? await HX.studioTools.saveMilestone() : null;
      if (r && r.ok) { milestoneAt = at; refreshNextSteps(); }
    } });
    if (played.length >= 2) add('polish', 'Polish mix (keep human dynamics)', 'Scans the mix and suggests gentle fixes. You approve every change.', 55, () => { HX.setView && HX.setView('review'); return HX.runScan && HX.runScan(); });
    add('share', 'Share link for bandmate overdub', 'Let bandmates hear the song on their phone, practise and leave notes. Recording there needs a collab site.', 50, tool('collab'));
    return out.sort((a, b) => b.score - a.score).slice(0, 3);
  }
  function runNextStep(st) {
    if (st.id !== 'milestone') nextUsed.add(st.id);
    Promise.resolve().then(() => st.run()).catch((e) => HX.toast && HX.toast('Could not do that: ' + ((e && e.message) || e), 5000)).then(refreshNextSteps);
  }
  function fillNextSteps(row, steps) {
    row.innerHTML = '';
    row.append(h('span.as-next-lbl', null, 'Next step'));
    steps.forEach((st) => row.append(h('button.chip-btn.as-next-chip', { type: 'button', title: st.title, 'data-next': st.id, onclick: () => runNextStep(st) }, st.label)));
  }
  const nextSig = (steps) => steps.map((x) => x.id + '|' + x.label + '|' + x.title).join('\n');
  function placeNextSteps(host) {
    const steps = nextSteps();
    nextFor = nextSig(steps);
    if (!steps.length) return;
    const row = h('div.as-next', { role: 'group', 'aria-label': 'Suggested next steps' });
    fillNextSteps(row, steps);
    host.append(row);
  }
  /* selecting a track or making an edit updates the row where it stands: the conversation is not drawn again */
  function refreshNextSteps() {
    const row = body && body.querySelector ? body.querySelector('.as-next') : null;
    if (!row) return;
    const steps = nextSteps(), sig = nextSig(steps);
    if (sig === nextFor) return;
    nextFor = sig;
    if (steps.length) fillNextSteps(row, steps); else row.remove();
  }
  let nextTimer = 0;
  /* the view's own suggestions. The ones the "Next step" row below them shows already are left out: never the same button twice */
  function viewChips(view) {
    return HX.chatSuggest ? HX.chatSuggest.get(view).filter((c) => !/^next_/.test(c.id)) : [];
  }
  const nextSoon = () => { clearTimeout(nextTimer); nextTimer = setTimeout(refreshNextSteps, 120); };
  HX.assistantNextSteps = () => nextSteps().map((x) => ({ id: x.id, label: x.label, title: x.title }));
  if (HX.chatSuggest && typeof HX.chatSuggest.setNextSteps === 'function') HX.chatSuggest.setNextSteps(nextSteps);
  function msgEl(m) {
    const el = h('div.msg.' + m.role, { html: m.html });
    if (m.typing) el.innerHTML = '<span class="typing"><i></i><i></i><i></i></span>';
    /* what the Assistant read before answering, so you can see what its reply is based on */
    if (m.reads && m.reads.length) el.prepend(h('div.reads', null, m.reads.map((r) => h('span', null, r.label || r.tool))));
    if (m.intro && (m.real || msgs[msgs.length - 1] === m)) placeNextSteps(el);
    if (m.chips) el.append(h('div.chips', { style: { marginTop: '6px' } }, m.chips.map((c) => h('button.chip-btn', { onclick: () => HX.assistantAsk(c) }, c))));
    return el;
  }

  /* ── change cards ── */
  function opRow(o) {
    const t = HX.track(o.trackId);
    let name = '', b = o.before, a = o.after, unit = ' dB', delta = '';
    const f = (v) => HX.fmtDb(v, true);
    switch (o.param) {
      case 'fader': name = 'Volume'; delta = HX.fmtDelta(a - b, ' dB'); b = f(b); a = f(a); break;
      case 'send': {
        const s = t && Array.isArray(t.sends) ? t.sends.find((x) => x.index === o.key) : null;
        name = 'Send → ' + (s ? s.name : ('Send #' + o.key));
        delta = HX.fmtDelta(a - b, ' dB'); b = f(b); a = f(a);
        break;
      }
      case 'pan': name = 'Pan'; b = HX.fmtPan(b); a = HX.fmtPan(a); break;
      case 'mute': name = 'Mute'; b = b ? 'on' : 'off'; a = a ? 'on' : 'off'; break;
      case 'solo': name = 'Solo'; b = b ? 'on' : 'off'; a = a ? 'on' : 'off'; break;
      case 'devOn': {
        const d = t && Array.isArray(t.devices) ? t.devices[o.key] : null;
        name = d ? d.name : ('Device #' + o.key);
        b = b ? 'on' : 'off'; a = a ? 'on' : 'off';
        break;
      }
      case 'devParam': {
        const d = t && Array.isArray(t.devices) ? t.devices[o.key[0]] : null;
        const p = d && Array.isArray(d.params) ? d.params[o.key[1]] : null;
        const u = (p && p.unit) || '';
        name = (d ? d.name : 'Device') + ' · ' + (p ? p.n : ('Param #' + o.key[1]));
        delta = HX.fmtDelta(a - b, ' ' + u);
        b = b + ' ' + u; a = a + ' ' + u;
        break;
      }
      case 'clipGain': {
        const hit = HX.findClip(o.key);
        const c = hit && hit.clip;
        name = 'Clip gain · ' + (c ? c.name : (o.key || 'clip'));
        delta = HX.fmtDelta(a - b, ' dB'); b = f(b) + ' dB'; a = f(a) + ' dB';
        break;
      }
    }
    return h('tr', null, h('td.tk', null, t ? t.name : '?'), h('td.pm', null, name), h('td.v', null, String(b)), h('td.arrow', null, '→'), h('td.v.after', null, String(a)), h('td.d', null, delta));
  }
  function cardEl(c) {
    const el = h('div.card' + (c.state === 'done' ? '.done' : c.state === 'cancelled' ? '.cancelled' : ''));
    const n = c.ops.length;
    el.append(h('div.card-h', null, h('b', null, c.title), h('small', null, c.action ? 'action' : n + ' change' + (n === 1 ? '' : 's'))));
    if (n) {
      el.append(h('table', null, c.ops.map(opRow)));
      const calls = c.ops.map((o) => { const d = HX.describeOp(o); return d.tool + ' ' + JSON.stringify(d.args); }).join('\n');
      el.append(h('details', null, h('summary', null, isSimpleLayoutActive() ? 'Technical details' : (HX.mcp.connected ? 'MCP calls to the engine' : 'MCP calls (mock: logged, not sent)') + ' · ' + n), h('pre', null, calls)));
    }
    if (c.note) el.append(h('div', { style: { padding: '4px 8px', color: 'var(--tx2)', fontSize: '10.5px', borderBottom: '1px solid var(--line)' } }, c.note));
    if (c.state === 'pending' && n) {
      const cb = h('input', { type: 'checkbox', onchange: (e) => (c.snapFirst = e.target.checked) });
      cb.checked = !!c.snapFirst;
      el.append(h('div.card-o', null, h('label', null, cb, 'Save a snapshot first ', isSimpleLayoutActive() ? null : h('span.mono', null, 'session_quick_snapshot')), h('span', null, 'Approving makes one undo step in this view (' + MOD + 'Z).')));
    }
    const foot = h('div.card-f');
    if (c.state === 'pending') {
      const real = HX.mcp.connected;       /* with an engine, Hear it really changes the open session (the app holds what puts it back) */
      if (n) foot.append(h('button.btn.ghost' + (c.audition ? '.on' : ''), { onclick: () => audition(c), 'data-info': real ? 'Hear it: really changes the open session until you press it again, cancel or approve. It counts as an unsaved change, and the app puts it back if this page closes · A' : 'Hear it before deciding: applies temporarily, nothing is recorded · A', style: c.audition ? { color: 'var(--ai)' } : null }, c.audition ? '◉ Hearing B' : '○ Hear it'));
      foot.append(h('span.note' + (c.audition && real ? '.live' : ''), c.audition && real ? { role: 'status', style: { color: 'var(--ai)', fontWeight: '600' } } : null, c.audition ? (real ? 'LIVE NOW: this really changes your open session while you listen. It is never saved: pressing Hear it again, Cancel or Approve puts it back first' : 'hearing it · temporary, not in undo') : 'nothing changes until you approve'));
      foot.append(h('button.btn.ai', { 'data-approve': '1', onclick: (e) => { if (tooSoon(e, c._seen)) return; approve(c); }, onkeydown: noRepeat }, 'Approve'), h('button.btn', { onclick: () => cancel(c) }, 'Cancel ', h('kbd', null, 'Esc')));
    } else if (c.state === 'done') {
      foot.append(h('span.state', null, c.result || 'Applied · one undo step (' + MOD + 'Z)'));
      const live = c.hist && S.history.includes(c.hist);
      if (c.hist && !live) foot.lastChild.textContent = S.future.includes(c.hist) ? 'Undone' : 'Applied · later undone or replaced';
      if (live) foot.append(h('button.btn.ghost', { onclick: () => { if (S.history[S.history.length - 1] === c.hist) HX.undo(); else HX.toast('Undo the newer changes first (' + MOD + 'Z)'); } }, 'Undo'));
    } else foot.append(h('span.state', null, 'Cancelled · nothing changed'));
    el.append(foot);
    return el;
  }
  function propose(card) {
    card.ops = card.ops.filter(Boolean);
    card.id = 'k' + (cards.length + 1); card.state = 'pending'; card._seen = Date.now();
    card.ops.forEach((o) => (o.before = HX.getVal(o)));
    card.ops = card.ops.filter((o) => o.before !== o.after);
    if (!card.ops.length && !card.action) return false;   /* nothing to change: no Approve card (the caller says so) */
    cards.push(card);
    msgs.push({ card });
    HX.emit('preview');
    HX.emit('assistant', { what: 'card' });
    return true;
  }
  /* Hear it. With an engine it is a real change to the open session, so the APP holds it: before the values are sent, the
     page tells the app (POST /api/chat/preview) what puts each one back; the app puts them back when the card is
     cancelled, approved or replaced, when the session is saved, and when this page stops answering (a reload, a closed
     tab). The page's heartbeat is that answer. */
  const PV_TOOLS = ['track_set_fader_db', 'track_set_fader_position', 'track_set_pan', 'track_set_mute', 'track_set_solo', 'track_set_send_level_db', 'track_set_send_level_position', 'plugin_set_enabled', 'plugin_set_parameter_by_index_value', 'plugin_set_parameter_by_index_interface'];
  const PV = { id: null, timer: null };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const APPROVE_AFTER = 800;           /* ms after a card appears before a keyboard press can approve it (a click with the mouse is never held back) */
  const tooSoon = (e, since) => e.detail === 0 && Date.now() - (since || 0) < APPROVE_AFTER;   /* detail 0: the click came from the keyboard (Enter / Space on the focused button) */
  const noRepeat = (e) => { if (e.repeat) { e.preventDefault(); e.stopPropagation(); } };     /* a held key is not a second click */
  function previewUndo(c) {
    return c.ops.filter((o) => !(HX.engineUndoOp && HX.engineUndoOp(o))).map((o) => { const d = HX.describeOp(Object.assign({}, o, { after: o.before })); return { tool: d.tool, arguments: d.args }; }).filter((u) => PV_TOOLS.includes(u.tool));
  }
  function beat() {
    clearInterval(PV.timer);
    PV.timer = setInterval(async () => {
      const c = cards.find((x) => x.id === PV.id && x.audition);
      if (!c) { clearInterval(PV.timer); return; }
      try { const r = await HX.api.post('/api/chat/preview', { id: c.id, beat: true }); if (r && r.live === false) { await stopAudition(c, 'the app took it back', true); HX.toast('Hear it was put back by the app'); } } catch (e) { /* the app is not answering: it will put it back by itself */ }
    }, 2000);
  }
  async function stopAudition(c, why, served) {
    if (!c.audition) return;
    c.audition = false;
    if (PV.id === c.id) { PV.id = null; clearInterval(PV.timer); }
    if (c.heldByApp) {
      c.heldByApp = false;
      await sleep(120);                                   /* the page's own throttled sends (40 ms) land first */
      if (!served) { try { await HX.api.post('/api/chat/preview', { id: c.id, end: true, why }); } catch (e) { HX.toast('Hear it could not be put back: ' + e.message + ' Check the values, or Undo.', 5200); } }
      c.ops.forEach((o) => HX.setLocal(o, o.before));    /* the view; the app put the engine back */
    } else c.ops.forEach((o) => HX.live(o, o.before));   /* the mock: nothing real was changed */
    HX.log(HX.mcp.connected ? 'mcp' : 'mock', 'audition A · ' + c.title + ' (' + why + ')');
  }
  HX.onEnd((why) => Promise.all(cards.filter((c) => c.audition).map((c) => stopAudition(c, why || 'ended').catch(() => {}))).then(() => renderBody()));
  async function audition(c) {
    if (c.audition) { await stopAudition(c, 'pressed again'); renderBody(); return; }
    for (const x of cards.filter((y) => y !== c && y.audition)) await stopAudition(x, 'another card was tried', true);   /* the app replaces it too */
    if (HX.mcp.connected) {
      const undo = previewUndo(c);
      if (undo.length) {
        try { await HX.api.post('/api/chat/preview', { id: c.id, title: c.title, undo }); } catch (e) { HX.toast('Hear it could not start: ' + e.message, 4200); return; }
        c.heldByApp = true; PV.id = c.id; beat();
      }
    }
    c.audition = true;
    c.ops.forEach((o) => HX.live(o, o.after));
    HX.log(HX.mcp.connected ? 'mcp' : 'mock', 'audition B · ' + c.title);
    renderBody();
    HX.emit('assistant', { what: 'hear' });
  }
  async function approve(c) {
    if (c.state !== 'pending' || c._answering) return;   /* Esc and a click a moment apart: the first one wins */
    c._answering = true;
    try { await approveNow(c); } finally { c._answering = false; }
  }
  async function approveNow(c) {
    if (c.audition) await stopAudition(c, 'approved');   /* back to the real before-state first: a "snapshot first" holds it, the commit sends the new values */
    c.state = 'done';
    if (c.snapFirst && c.ops.length) {
      try {
        if (HX.mcp.connected) await HX.mcp.call('session_quick_snapshot', { switchToSnapshot: false });
        else HX.log('mock', 'session_quick_snapshot {"switchToSnapshot":false}');
        S.session.snapshots.push({ name: S.session.name + ' — before “' + c.title + '”', when: 'just now' });
        HX.emit('snapshots');
      } catch (e) { HX.toast('Snapshot failed, nothing applied: ' + e.message, 3600); c.state = 'pending'; renderBody(); return; }
    }
    try {
      if (c.action) { c.result = (await c.action()) || 'Done'; }
      else {
        const top = S.history[S.history.length - 1];
        await HX.commit('Assistant: ' + c.title, c.ops.map((o) => Object.assign({}, o)), 'assistant');
        const now = S.history[S.history.length - 1];
        c.hist = now !== top ? now : null;                 /* a commit that pushed nothing leaves nothing to undo (never the user's earlier edit) */
        if (!c.hist) c.result = 'Nothing changed';
      }
    } catch (e) {
      /* it used to read "done" with nothing changed and no way to try again */
      c.state = 'pending';
      HX.toast('That change could not be applied: ' + (e && e.message ? e.message : e) + '. The card is still open: try again, or Cancel.', 4600);
      HX.emit('preview'); renderBody();
      return;
    }
    HX.emit('preview'); renderBody();
    HX.emit('assistant', { what: 'answered', how: 'approved' });
    if (c.after) setTimeout(() => { ai(c.after); renderBody(); }, 350);
  }
  async function cancel(c) {
    if (c.state !== 'pending' || c._answering) return;
    c._answering = true;
    try { if (c.audition) await stopAudition(c, 'cancelled'); } finally { c._answering = false; }
    c.state = 'cancelled'; HX.emit('preview'); renderBody();
    HX.emit('assistant', { what: 'answered', how: 'cancelled' });
  }
  const lastPending = () => [...cards].reverse().find((c) => c.state === 'pending');

  /* ── the scripted brain ── */
  const T = (name) => HX.trackByName(name) || HX.allTracks().find((t) => t.name.toLowerCase().includes(name.toLowerCase()));
  const ALIAS = [['lead', 'Lead Vocal'], ['vocal', 'Lead Vocal'], ['vox', 'Lead Vocal'], ['harmony 1', 'Harmony 1'], ['harm 1', 'Harmony 1'], ['harmony 2', 'Harmony 2'], ['harm 2', 'Harmony 2'], ['drum', 'Drums'], ['bass', 'Bass'], ['key', 'Keys'], ['piano', 'Keys'], ['guitar', 'Guitar'], ['gtr', 'Guitar'], ['reverb', 'Reverb'], ['master', 'Master']];
  function findTrack(q) {
    for (const t of HX.allTracks()) if (q.includes(t.name.toLowerCase())) return t;
    const words = q.split(/[^a-z0-9]+/);
    for (const t of HX.allTracks()) if (t.name.toLowerCase().split(/[^a-z0-9]+/).some((w) => w.length > 2 && words.some((x) => x === w || x === w + 's'))) return t;
    for (const [a, n] of ALIAS) if (q.includes(a)) { const t = T(n); if (t) return t; }
    return null;
  }
  const fader = (t, db) => ({ trackId: t.id, param: 'fader', after: Math.round(db * 10) / 10 });
  const sendOp = (t, db) => ({ trackId: t.id, param: 'send', key: t.sends[0].index, after: Math.round(db * 10) / 10 });
  function devOp(t, devName, pName, v) {
    const di = t.devices.findIndex((d) => d.name === devName); if (di < 0) return null;
    const pi = t.devices[di].params.findIndex((p) => p.n === pName); if (pi < 0) return null;
    return Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], after: v, realIndex: t.devices[di].params[pi].realIndex }, t.devices[di].real ? { pluginIndex: t.devices[di].index } : null);
  }
  const clipOp = (t, name, add) => { const c = t && t.clips.find((c) => c.name === name); return c ? { trackId: t.id, param: 'clipGain', key: c.id, after: Math.round((c.gainDb + add) * 10) / 10 } : null; };

  /* ── Inline 2-step Free Google Gemini Setup Card & beginner starter chips ── */
  function isSimpleLayoutActive() {
    if (HX.layoutMode && typeof HX.layoutMode.get === 'function') return HX.layoutMode.get() === 'simple';
    if (typeof document !== 'undefined' && document && document.documentElement && document.documentElement.dataset) {
      return document.documentElement.dataset.layoutMode === 'simple';
    }
    return false;
  }
  function starterChips() {
    const modeChip = isSimpleLayoutActive() ? 'Switch to Advanced mode' : 'Switch to Simple mode';
    const curEmu = (HX.emulator && typeof HX.emulator.get === 'function') ? HX.emulator.get() : 'default';
    const emuChip = curEmu === 'gb' ? 'Switch to Logic-style' : 'Switch to GB-style';
    return ['New project', 'Open existing session', modeChip, emuChip, 'Where is Export?', 'Open DJ Mode'];
  }
  function isAiUnconfigured(st) {
    if (!st || !st.settings) return false;
    const s = st.settings;
    const provs = Array.isArray(s.providers) ? s.providers : [];
    const cur = provs.find((x) => x && x.id === s.provider);
    const clis = Array.isArray(st.clis) ? st.clis : (Array.isArray(s.clis) ? s.clis : []);
    if (cur && cur.id === 'cli') {
      return !clis.some((c) => c && c.available && (!cur.model || c.id === cur.model));
    }
    if (cur && (cur.key_hint || cur.no_key)) return false;
    if (provs.some((x) => x && x.key_hint)) return false;
    return true;
  }
  function shouldShowQuickAiCard() {
    return !!(HX.api && HX.api.inApp && ((quickAi.unconfigured && !quickAi.dismissed) || quickAi.forceOpen));
  }
  function openQuickAiCard() {
    quickAi.forceOpen = true;
    quickAi.dismissed = false;
    quickAi.error = '';
    const appEl = HX.$('#app');
    if (guidedChat() && HX.chatDock && HX.chatDock.setMode) HX.chatDock.setMode('float', { skipSave: true });   /* the setup card belongs to the Assistant's own window */
    if (appEl && appEl.classList && appEl.classList.contains('dock-min') && HX.toggleDock) HX.toggleDock();
    if (HX.showAssistantInClip) HX.showAssistantInClip();
    if (appEl && appEl.classList && appEl.classList.contains('as-solo-compact') && HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(true);
    setTab('chat');
    renderBody();
  }
  function sanitizeKeyError(err, rawKey) {
    let msg = String((err && err.message) || err || 'Could not connect. Check your key and try again.');
    if (rawKey && rawKey.length >= 4) msg = msg.split(rawKey).join('[key]');
    msg = msg.replace(/AIza[0-9A-Za-z_-]{8,}/g, '[key]');
    const m = msg.match(/^.*?[.!?](?=\s+|$)/);
    return (m ? m[0] : msg).slice(0, 180);
  }
  async function submitQuickGeminiKey(rawKeyInput, listenChecked) {
    const key = String(rawKeyInput || '').trim();
    if (!key) {
      quickAi.error = 'Paste your Google Gemini API key first.';
      renderBody();
      return false;
    }
    const prevProvider = quickAi.prevProvider || 'anthropic';
    const hadGeminiKey = !!quickAi.hadGeminiKey;
    quickAi.busy = true;
    quickAi.error = '';
    quickAi.listenEnabled = !!listenChecked;
    renderBody();
    const payload = { provider: 'gemini', key: key, model: 'gemini-flash-latest' };
    if (listenChecked) payload.listen_provider = 'gemini';
    let saved = false;
    try {
      const savedView = await HX.api.post('/api/chat/settings', payload);
      saved = true;
      const testRes = await HX.api.post('/api/chat/models', { provider: 'gemini' });
      if (testRes && testRes.error) throw new Error(testRes.error);
      quickAi.busy = false;
      quickAi.unconfigured = false;
      quickAi.hadGeminiKey = true;
      quickAi.forceOpen = false;
      quickAi.dismissed = false;
      quickAi.error = '';
      quickAi.connectedMsg = 'Free Google Gemini AI is live! Talk or type anything below.';
      if (HX.emit) HX.emit('chat-settings', savedView);
      await realPoll(true);
      if (!R.on) {
        R.on = true;
        R.label = 'Google Gemini · gemini-flash-latest';
        setTag();
      }
      renderBody();
      return true;
    } catch (err) {
      if (saved) {
        const revert = hadGeminiKey ? { provider: 'gemini', restore_prev_key: true } : { provider: 'gemini', forget: true };
        if (listenChecked) revert.listen_provider = '';
        await HX.api.post('/api/chat/settings', revert).catch(() => {});
        if (prevProvider && prevProvider !== 'gemini') {
          await HX.api.post('/api/chat/settings', { provider: prevProvider }).catch(() => {});
        }
      }
      quickAi.busy = false;
      quickAi.error = sanitizeKeyError(err, key);
      renderBody();
      return false;
    }
  }
  async function activateQuickCli(cli) {
    if (!cli || !cli.id) return false;
    const prevProvider = quickAi.prevProvider || 'anthropic';
    quickAi.busy = true;
    quickAi.error = '';
    renderBody();
    let saved = false;
    try {
      const savedView = await HX.api.post('/api/chat/settings', { provider: 'cli', model: cli.id });
      saved = true;
      const testRes = await HX.api.post('/api/chat/models', { provider: 'cli' });
      if (testRes && testRes.error) throw new Error(testRes.error);
      quickAi.busy = false;
      quickAi.unconfigured = false;
      quickAi.forceOpen = false;
      quickAi.dismissed = false;
      quickAi.error = '';
      quickAi.connectedMsg = (cli.name || cli.id) + ' is live! Talk or type anything below.';
      if (HX.emit) HX.emit('chat-settings', savedView);
      await realPoll(true);
      if (!R.on) {
        R.on = true;
        R.label = 'Installed AI CLI · ' + cli.id;
        setTag();
      }
      renderBody();
      return true;
    } catch (err) {
      if (saved && prevProvider && prevProvider !== 'cli') {
        await HX.api.post('/api/chat/settings', { provider: prevProvider }).catch(() => {});
      }
      quickAi.busy = false;
      quickAi.error = sanitizeKeyError(err, '');
      renderBody();
      return false;
    }
  }
  function buildQuickAiSuccessBanner() {
    return h('div.msg.ai#asQuickAiSuccess', {
      role: 'status',
      style: {
        border: '1px solid rgba(86,185,134,0.55)',
        background: 'rgba(86,185,134,0.12)',
        color: 'var(--tx0, #f2eee6)',
        borderRadius: '8px',
        padding: '8px 10px',
      },
    }, h('b', null, '✓ '), quickAi.connectedMsg);   /* the tick takes the text color: the fixed green was under 3:1 on the light themes */
  }
  function buildQuickAiCard() {
    const keyInput = h('input#asQuickGeminiKey', {
      type: 'password',
      placeholder: 'Paste your key (starts with AIza…)',
      autocomplete: 'off',
      spellcheck: 'false',
      'aria-label': 'Google Gemini API key',
      disabled: quickAi.busy ? true : undefined,
      style: {
        flex: '1 1 160px',
        minWidth: '0',
        height: '28px',
        padding: '0 8px',
        borderRadius: '6px',
        border: '1px solid var(--line2, #3a3f4b)',
        background: 'var(--bg0, #12151c)',
        color: 'var(--tx0, #f2eee6)',
        fontSize: '12px',
      },
      onkeydown: (e) => {
        if (e && e.key === 'Enter') {
          e.preventDefault();
          const v = keyInput.value;
          keyInput.value = '';
          submitQuickGeminiKey(v, !!(listenCb && listenCb.checked));
        }
      },
    });
    const listenCb = h('input#asQuickGeminiListen', {
      type: 'checkbox',
      checked: quickAi.listenEnabled ? true : undefined,
      onchange: (e) => { quickAi.listenEnabled = !!(e && e.target && e.target.checked); },
    });
    const saveBtn = h('button.btn.ai#asQuickGeminiSave', {
      type: 'button',
      disabled: quickAi.busy ? true : undefined,
      onclick: () => {
        const v = keyInput.value;
        keyInput.value = '';
        submitQuickGeminiKey(v, !!(listenCb && listenCb.checked));
      },
    }, quickAi.busy ? 'Connecting…' : 'Activate Free AI');

    const card = h('div.card.as-quick-ai#asQuickAiCard', {
      style: {
        border: '1px solid rgba(176,152,240,0.45)',
        borderRadius: '8px',
        background: 'var(--bg1, #191d26)',
        padding: '10px',
        display: 'flex',
        flexDirection: 'column',
        gap: '8px',
      },
    });
    card.append(
      h('div.card-h', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', padding: '0', borderBottom: 'none' } },
        h('b', null, 'Turn on Free AI (Google Gemini)'),
        /* A solid badge in the theme's own text and panel colors. It was a fixed green on a tint of itself:
           4.19:1 in Dark, 1.71 in Light, 1.35 in Paper and 1.03 in Session-Classic (WCAG asks 4.5:1). */
        h('span', {
          style: {
            fontSize: '10px',
            fontWeight: '600',
            padding: '2px 7px',
            borderRadius: '99px',
            background: 'var(--bg2, #232a36)',
            border: '1px solid var(--tx1, #d2dae6)',
            color: 'var(--tx0, #f2eee6)',
            whiteSpace: 'nowrap',
          },
        }, 'Free · No card')),
      h('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' } },
        h('a.btn#asQuickGeminiLink', {
          href: 'https://aistudio.google.com/apikey',
          target: '_blank',
          rel: 'noopener',
          style: {
            display: 'inline-flex',
            alignItems: 'center',
            textDecoration: 'none',
            fontWeight: '600',
            padding: '4px 10px',
            borderRadius: '6px',
            border: '1px solid rgba(176,152,240,0.5)',
            background: 'rgba(176,152,240,0.14)',
            color: 'var(--tx0, #f2eee6)',
          },
        }, '1. Get Free Google Key ↗')),
      h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
        keyInput,
        saveBtn),
      h('label', { style: { display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '11px', color: 'var(--tx2, #a8b0bf)', cursor: 'pointer' } },
        listenCb,
        'Let AI listen to my mixes too (optional)'),
      h('div#asQuickGeminiErr', {
        role: 'alert',
        hidden: !quickAi.error,
        /* the message in the text color, marked as an error by the red bar: the fixed red text was 3.31:1 in
           Light, 2.58 in Paper and 1.94 in Session-Classic */
        style: { color: 'var(--tx0, #f2eee6)', borderLeft: '3px solid var(--bad, #e05a54)', paddingLeft: '7px', fontSize: '11px', lineHeight: '1.35' },
      }, quickAi.error || '')
    );

    if (quickAi.clis && quickAi.clis.length) {
      const primaryCli = quickAi.clis[0];
      const cliRow = h('div', { style: { display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' } },
        h('button.btn.ghost#asQuickCliBtn', {
          type: 'button',
          style: { maxWidth: '100%', height: 'auto', whiteSpace: 'normal', textAlign: 'left' },      // a narrow chat wraps it instead of cutting it
          disabled: quickAi.busy ? true : undefined,
          onclick: () => activateQuickCli(primaryCli),
        }, 'Or use installed ' + (primaryCli.name || primaryCli.id) + ' (no key needed)'));
      quickAi.clis.slice(1).forEach((extraCli) => {
        cliRow.append(h('button.btn.ghost', {
          type: 'button',
          disabled: quickAi.busy ? true : undefined,
          onclick: () => activateQuickCli(extraCli),
        }, 'Use ' + (extraCli.name || extraCli.id)));
      });
      card.append(cliRow);
    }

    card.append(
      h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', paddingTop: '4px', borderTop: '1px solid var(--line, rgba(255,255,255,0.08))', fontSize: '11px' } },
        h('button.btn.ghost#asQuickAiOther', {
          type: 'button',
          style: { fontSize: '11px', padding: '2px 6px' },
          onclick: () => {
            if (typeof window.openSetup === 'function') window.openSetup();
            else if (HX.openAppOverlay) HX.openAppOverlay('setup');
          },
        }, 'Other AI / Ollama…'),
        h('button.btn.ghost#asQuickAiSkip', {
          type: 'button',
          style: { fontSize: '11px', padding: '2px 6px' },
          onclick: () => {
            quickAi.dismissed = true;
            quickAi.forceOpen = false;
            quickAi.error = '';
            renderBody();
          },
        }, 'Skip for now'))
    );
    return card;
  }

  /* ── Safe Allowlisted Studio UI Chrome Action Executor (deduped by item.id) ── */
  function executeAssistantUiAction(item) {
    if (!item || typeof item !== 'object' || typeof item.action !== 'string') {
      return { ok: false, error: 'Invalid UI action' };
    }
    const id = item.id ? String(item.id) : '';
    if (id && executedUiActionIds[id]) {
      return { ok: true, skipped: true, id: id, action: item.action };
    }
    if (id) executedUiActionIds[id] = true;
    const act = String(item.action).trim().toLowerCase();
    const p = (item.params && typeof item.params === 'object') ? item.params : {};
    const appEl = HX.$('#app');
    let ran = false;

    switch (act) {
      case 'set_view': {
        const v = String(p.view || '').trim().toLowerCase();
        if (!v) return { ok: false, error: 'Missing view' };
        if (v === 'looper' && typeof HX.openLooperView === 'function') { HX.openLooperView(); ran = true; }
        else if (typeof HX.setView === 'function') { HX.setView(v); ran = true; }
        break;
      }
      case 'set_layout_mode': {
        const m = String(p.mode || '').trim().toLowerCase();
        if (m !== 'simple' && m !== 'advanced') return { ok: false, error: 'Invalid layout mode' };
        if (HX.layoutMode && typeof HX.layoutMode.set === 'function') { HX.layoutMode.set(m); ran = true; }
        else if (typeof HX.setLayoutMode === 'function') { HX.setLayoutMode(m); ran = true; }
        else {
          if (typeof document !== 'undefined' && document && document.documentElement && document.documentElement.dataset) {
            document.documentElement.dataset.layoutMode = m;
          }
          try { if (typeof localStorage !== 'undefined' && localStorage) localStorage.setItem('hx_layout_mode', m); } catch (_) {}
          if (HX.emit) HX.emit('layout-mode', m);
          ran = true;
        }
        break;
      }
      case 'set_emulator': {
        const emu = String(p.emulator || '').trim().toLowerCase();
        if (!emu) return { ok: false, error: 'Missing emulator' };
        if (HX.emulator && typeof HX.emulator.set === 'function') { HX.emulator.set(emu); ran = true; }
        else if (typeof HX.setEmulator === 'function') { HX.setEmulator(emu); ran = true; }
        else {
          if (typeof document !== 'undefined' && document && document.documentElement && document.documentElement.dataset) {
            document.documentElement.dataset.emulator = emu;
          }
          try { if (typeof localStorage !== 'undefined' && localStorage) localStorage.setItem('hx_emulator', emu); } catch (_) {}
          ran = true;
        }
        break;
      }
      case 'toggle_panel': {
        const panel = String(p.panel || '').trim().toLowerCase();
        const hasVis = typeof p.visible === 'boolean';
        if (panel === 'browser') {
          const isHidden = !!(appEl && appEl.classList && appEl.classList.contains('browser-min'));
          if (!hasVis || (p.visible && isHidden) || (!p.visible && !isHidden)) {
            if (typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
            else if (appEl && appEl.classList) appEl.classList.toggle('browser-min');
          }
          ran = true;
        } else if (panel === 'devices') {
          const isHidden = !!(appEl && appEl.classList && appEl.classList.contains('bottom-min'));
          if (!hasVis || (p.visible && isHidden) || (!p.visible && !isHidden)) {
            if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
          }
          ran = true;
        } else if (panel === 'assistant') {
          const isHidden = !!(appEl && appEl.classList && appEl.classList.contains('dock-min'));
          if (!hasVis || (p.visible && isHidden) || (!p.visible && !isHidden)) {
            if (typeof HX.toggleDock === 'function') HX.toggleDock();
          }
          ran = true;
        } else if (panel === 'push3') {
          if (HX.push3 && typeof HX.push3.toggle === 'function') {
            const isOpen = !!(HX.push3.isOpen && HX.push3.isOpen());
            if (!hasVis || (p.visible && !isOpen) || (!p.visible && isOpen)) HX.push3.toggle();
            ran = true;
          } else if (HX.controllerCompanion && typeof HX.controllerCompanion.open === 'function') {
            if (hasVis && !p.visible && typeof HX.controllerCompanion.close === 'function') HX.controllerCompanion.close();
            else HX.controllerCompanion.open('push3');
            ran = true;
          } else if (typeof HX.setView === 'function') {
            HX.setView('controller');
            ran = true;
          }
        }
        break;
      }
      case 'open_dialog': {
        const dlg = String(p.dialog || '').trim().toLowerCase();
        if (dlg === 'open_session') {
          if (typeof HX.openExistingSessionDialog === 'function') { HX.openExistingSessionDialog(); ran = true; }
          else if (typeof HX.openOpenSetDialog === 'function') { HX.openOpenSetDialog(); ran = true; }
        } else if (dlg === 'new_set_dialog') {
          if (typeof HX.openNewSetDialog === 'function') { HX.openNewSetDialog(); ran = true; }
        } else if (dlg === 'import_project') {
          if (typeof HX.importProject === 'function') { HX.importProject('', false); ran = true; }
          else { const b = HX.$('#btnFileImportProject'); if (b && b.click) { b.click(); ran = true; } }
        } else if (dlg === 'export') {
          if (HX.exportDialog && typeof HX.exportDialog.open === 'function') { HX.exportDialog.open(); ran = true; }
          else { const b = HX.$('#btnQuickExport'); if (b && b.click) { b.click(); ran = true; } }
        } else if (dlg === 'settings') {
          if (typeof HX.openSettings === 'function') { HX.openSettings(p.tab); ran = true; }
          else if (HX.settings && typeof HX.settings.open === 'function') { HX.settings.open(p.tab); ran = true; }
          else { const b = HX.$('#btnSettings'); if (b && b.click) { b.click(); ran = true; } }
        } else if (dlg === 'shortcuts') {
          if (typeof HX.openShortcuts === 'function') { HX.openShortcuts(); ran = true; }
          else if (typeof HX.showHelp === 'function') { HX.showHelp(); ran = true; }
        } else if (dlg === 'templates') {
          if (HX.templates && typeof HX.templates.open === 'function') { HX.templates.open(); ran = true; }
          else if (HX.templates && typeof HX.templates.openModal === 'function') { HX.templates.openModal(); ran = true; }
        } else if (dlg === 'tour') {
          if (HX.tour && typeof HX.tour.open === 'function') { HX.tour.open(); ran = true; }
          else { const b = HX.$('#btnTour'); if (b && b.click) { b.click(); ran = true; } }
        } else if (dlg === 'what_it_can_do') {
          if (typeof window.openWhatItCanDo === 'function') { window.openWhatItCanDo(); ran = true; }
        } else if (dlg === 'setup') {
          if (typeof window.openSetup === 'function') { window.openSetup(); ran = true; }
          else if (typeof HX.openAppOverlay === 'function') { HX.openAppOverlay('setup'); ran = true; }
        } else if (dlg === 'hypnojam') {
          if (typeof HX.openHypnoJam === 'function') { HX.openHypnoJam(); ran = true; }
          else if (HX.hypnoJam && typeof HX.hypnoJam.open === 'function') { HX.hypnoJam.open(); ran = true; }
        } else if (dlg === 'arranger') {
          if (typeof HX.openArranger === 'function') { HX.openArranger(); ran = true; }
          else if (HX.arranger && typeof HX.arranger.open === 'function') { HX.arranger.open(); ran = true; }
        } else if (dlg === 'groove_drummer') {
          if (typeof HX.openGrooveDrummer === 'function') { HX.openGrooveDrummer(); ran = true; }
          else if (HX.grooveDrummer && typeof HX.grooveDrummer.open === 'function') { HX.grooveDrummer.open(); ran = true; }
        } else if (dlg === 'theme') {
          if (HX.themes && typeof HX.themes.openPopover === 'function') { HX.themes.openPopover(HX.$('#btnTheme')); ran = true; }
          else { const b = HX.$('#btnTheme'); if (b && b.click) { b.click(); ran = true; } }
        }
        break;
      }
      case 'voice': {
        const cmd = String(p.command || '').trim().toLowerCase();
        if (cmd === 'start') {
          if (!(window.HXVoice && window.HXVoice.isListening()) && typeof HX.toggleAssistantVoice === 'function') HX.toggleAssistantVoice();
          ran = true;
        } else if (cmd === 'stop') {
          if (window.HXVoice && window.HXVoice.isListening() && typeof HX.toggleAssistantVoice === 'function') HX.toggleAssistantVoice();
          ran = true;
        } else if (cmd === 'speak_on') {
          if (!window.HXVoice || !window.HXVoice.isSpeakEnabled()) {
            if (typeof HX.toggleAssistantSpeak === 'function') HX.toggleAssistantSpeak();
          }
          ran = true;
        } else if (cmd === 'speak_off') {
          if (window.HXVoice && window.HXVoice.isSpeakEnabled() && typeof HX.toggleAssistantSpeak === 'function') HX.toggleAssistantSpeak();
          ran = true;
        }
        break;
      }
      case 'zoom': {
        const cmd = String(p.command || '').trim().toLowerCase();
        if (cmd === 'in') {
          if (typeof HX.zoomBy === 'function') { HX.zoomBy(1.25); ran = true; }
          else if (typeof HX.getUiZoomPct === 'function' && typeof HX.setUiZoomPct === 'function') { HX.setUiZoomPct(Math.min(130, HX.getUiZoomPct() + 10)); ran = true; }
        } else if (cmd === 'out') {
          if (typeof HX.zoomBy === 'function') { HX.zoomBy(0.8); ran = true; }
          else if (typeof HX.getUiZoomPct === 'function' && typeof HX.setUiZoomPct === 'function') { HX.setUiZoomPct(Math.max(70, HX.getUiZoomPct() - 10)); ran = true; }
        } else if (cmd === 'reset') {
          if (typeof HX.setScale === 'function') { HX.setScale('xlarge'); ran = true; }
          else if (typeof HX.setUiZoomPct === 'function') { HX.setUiZoomPct(100); ran = true; }
        } else if (cmd === 'fit') {
          if (typeof HX.setView === 'function') HX.setView('arrange');
          if (typeof HX.zoomFit === 'function') { HX.zoomFit(); ran = true; }
        }
        break;
      }
      case 'set_theme': {
        const th = String(p.theme || '').trim().toLowerCase();
        if (th === 'toggle' && typeof HX.toggleTheme === 'function') { HX.toggleTheme(); ran = true; }
        else if (th && typeof HX.setTheme === 'function') { HX.setTheme(th); ran = true; }
        if (p.scheme && typeof HX.setScheme === 'function') { HX.setScheme(String(p.scheme)); ran = true; }
        break;
      }
      case 'open_app_tab': {
        const tb = String(p.tab || '').trim().toLowerCase();
        const hashMap = { songs: 'home', prefs: 'prefs', wiki: 'wiki', teach: 'teach', store: 'store', workshop: 'create' };
        const hash = hashMap[tb];
        if (!hash) return { ok: false, error: 'Invalid app tab' };
        if (typeof HX.openAppOverlay === 'function') { HX.openAppOverlay(hash); ran = true; }
        else if (typeof HX.leavePage === 'function') { HX.leavePage('/#' + hash); ran = true; }
        break;
      }
      default:
        return { ok: false, error: 'Unsupported UI action: ' + act };
    }

    if (ran && item.summary && typeof HX.toast === 'function') HX.toast(item.summary, 2200);
    if (HX.emit) HX.emit('assistant-ui-action', item);
    return { ok: ran, id: id, action: act, params: p, summary: item.summary || '' };
  }
  HX.executeAssistantUiAction = executeAssistantUiAction;
  function drainUiActions(list) {
    const results = [];
    if (!Array.isArray(list)) return results;
    for (let i = 0; i < list.length; i++) {
      const it = list[i];
      if (!it || !it.action) continue;
      if (it.id && executedUiActionIds[String(it.id)]) continue;
      results.push(executeAssistantUiAction(it));
    }
    return results;
  }

  /* ── Local / Offline Omniscient Studio Guide & Direct Action Router ── */
  const STUDIO_GUIDE_INDEX = [
    { id: 'metronome', name: 'Metronome (click)', where: 'Transport bar at the top -> metronome button. Click ▾ beside it sets how loud the click is, CI the bars it counts in before you record.', key: 'K', info: 'Clicks the beat while you play or record. It is never in your export.', kw: ['metronome', 'click', 'click track', 'count in', 'count-in'], chip: 'Toggle metronome' },
    { id: 'tempo', name: 'Tempo & Time Signature', where: 'Transport bar at the top -> the BPM number (drag it, or click and type), the Tap button and the time signature beside it', key: 'T', info: 'How fast the song is. Tap the beat 4 to 8 times and the tempo follows your tapping.', kw: ['tempo', 'bpm', 'tap tempo', 'time signature', 'speed of the song'], chip: null },
    { id: 'loop', name: 'Loop Playback', where: 'Transport bar at the top -> loop button', key: 'L', info: 'Plays one part of the song over and over.', kw: ['loop button', 'loop playback', 'repeat', 'cycle'], chip: 'Toggle loop' },
    { id: 'undo_save', name: 'Undo & Save', where: 'Undo: the arrow buttons at the top. Save: Top bar -> File -> Save', key: '⌘Z / ⌘S', info: 'Undo takes back the last change, and the one before it, and so on. ⇧⌘Z puts it back.', kw: ['undo', 'redo', 'go back a step', 'save my song', 'how do i save'], chip: null },
    { id: 'add_track', name: 'Add a Track', where: 'Arrange view -> + Track above the track list', key: '⌥⌘N', info: 'Adds an audio track, a MIDI track or a bus. You can also drag a song file onto the empty space.', kw: ['add a track', 'new track', 'add track', 'audio track', 'midi track'], chip: 'Open Arrange' },
    { id: 'simple_advanced', name: 'Simple & Advanced Mode', where: 'Top bar -> Simple / Advanced switcher', key: '', info: 'Simple Mode shows a clean, voice-first beginner layout; Advanced Mode reveals every pro view and rack.', kw: ['simple', 'advanced', 'beginner', 'pro mode', 'layout mode'], chip: 'Switch to Simple mode' },
    { id: 'emulators', name: 'DAW Emulator Layouts', where: 'Top bar -> Emulator ▾ (or View -> DAW Emulator Mode…)', key: '⇧⌘E', info: 'Switch complete look, track header side, and shortcuts between HypnoDAW Native, GB-style, Logic-style, PT-style, and Ableton Live.', kw: ['emulator', 'gb', 'gb-style', 'home studio', 'logic', 'logic-style', 'pt', 'pt-style', 'ableton', 'live 12', 'keymap'], chip: 'Switch to GB-style' },
    { id: 'voice', name: 'Voice Mode & Read Replies Aloud', where: 'Assistant dock -> Talk to AI / mic button & speaker icon (Menu ▾ -> Read Replies Aloud)', key: '⌥⇧V', info: 'Talk to the AI hands-free and optionally hear replies read aloud. Approvals still require a click.', kw: ['voice', 'mic', 'talk', 'speak', 'read aloud', 'tts', 'dictate'], chip: 'Turn on read aloud' },
    { id: 'new_project', name: 'New Project & New Set', where: 'Top bar -> File -> New Set… (⌘N) or Start screen New Project', key: '⌘N', info: 'Start a fresh Untitled project immediately or pick a custom folder and name.', kw: ['new project', 'new set', 'new song', 'create project', 'blank'], chip: 'New project' },
    { id: 'open_session', name: 'Open Existing Session & Scan Local Projects', where: 'Top bar -> File -> Open Set… (⌘O) or Open Existing Session popup', key: '⌘O', info: 'Scan your computer for .ardour, .als, .logicx, .band, .rpp, .dawproject, and .mid projects, browse files, or drag and drop.', kw: ['open session', 'open set', 'existing session', 'scan local projects', 'scan projects', 'recent'], chip: 'Open existing session' },
    { id: 'import', name: 'Import Audio & External DAW Projects', where: 'File -> Import Project (.als / Stems)… or drag & drop .m4a/.mp3/.wav/.flac onto Arrangement', key: '', info: 'Import multi-format audio (.m4a, .mp3, .wav, .flac, .aif, .ogg) or .band/.logicx/.als/.rpp/.dawproject/.mid sessions.', kw: ['import', 'm4a', 'mp3', 'wav', 'flac', 'band', 'logicx', 'als', 'rpp', 'dawproject', 'audio import'], chip: 'Open Import Project' },
    { id: 'export', name: 'Export Audio & Stems', where: 'Top bar -> Export button (or File -> Export Audio / Stems…)', key: '⇧⌘R', info: 'Export full mix or individual stems to WAV, FLAC, or MP3 with loudness normalization.', kw: ['export', 'bounce', 'render', 'wav', 'mp3', 'flac', 'export stems'], chip: 'Open Export' },
    { id: 'arrange', name: 'Arrangement View', where: 'Top bar -> Arrange tab (or View -> Arrange View)', key: '⌘1', info: 'Main horizontal timeline for audio/MIDI tracks, fades, warp, locators, and automation. Tab switches Arrange/Session.', kw: ['arrange', 'arrangement', 'timeline'], chip: 'Open Arrange' },
    { id: 'session', name: 'Session View & Auto Scenes', where: 'Top bar -> Session tab (View -> Session View) · toolbar ✦ Auto Scenes', key: '⌘2', info: 'Live clip-launching matrix and scenes, plus Auto Scenes to auto-slice song sections from Arrangement.', kw: ['session', 'clips', 'scenes', 'auto scenes'], chip: 'Open Session' },
    { id: 'mixer', name: 'Mixer & Track Groups', where: 'Top bar -> Mixer tab (View -> Mixer View); Create -> Group Selected Tracks (⌘G)', key: '⌘3', info: 'Channel strips, faders, sends, insert FX, Master strip, Mix A/B, Mono check, and Track Groups.', kw: ['mixer', 'faders', 'groups', 'track groups', 'bus', 'sends'], chip: 'Open Mixer' },
    { id: 'review', name: 'Review & Mix Scan', where: 'Top bar -> Review tab (or Tools ▾ -> Scan Mix)', key: '⌘4', info: 'Scan vocal levels, harmony balance, comp edges, pitch, timing, masking, and loudness, then A/B and approve fixes.', kw: ['review', 'scan mix', 'findings', 'vocal level'], chip: 'Open Review' },
    { id: 'record', name: 'Record View', where: 'Top bar -> View -> Record View (global Record arm: F9)', key: '⌘5', info: 'Focused recording mode with inputs, big transport clock, meter bridge, soundcheck, count-in, and punch in/out.', kw: ['record', 'recording', 'soundcheck', 'meter bridge', 'punch', 'count-in'], chip: 'Open Record' },
    { id: 'dj', name: 'DJ Mode (Entrancer)', where: 'Top bar -> DJ tab (or View -> DJ View)', key: '⌘6', info: 'Live DJ performance rack with 3-band kill EQ, washout transitions, and momentary FX.', kw: ['dj', 'dj mode', 'entrancer', 'kill eq', 'washout'], chip: 'Open DJ Mode' },
    { id: 'modular', name: 'Modular Rack', where: 'Top bar -> Create -> Open Modular Rack… (also in Tools ▾)', key: '', info: '10-module Eurorack synthesizer with braided patch cables, keyboard strip, Follow Song MIDI, and Record to Song Track.', kw: ['modular', 'modular rack', 'eurorack', 'patch cables', 'synth'], chip: 'Open Modular Rack' },
    { id: 'looper', name: '32-Track Loop Station', where: 'Top bar -> Looper tab (or View -> Loop Station)', key: '⌘9', info: 'Expandable 32-track live looper with Grid/Freeform timing, 24-pad Drum Kit, 40-patch Synth, Smart FX, and Master DJ FX.', kw: ['looper', 'loop station', '32-track', 'live looper'], chip: 'Open Looper' },
    { id: 'controller', name: 'Control Surface Companion & Push 3', where: 'Top bar -> View -> Control Surface Companion (or View -> Toggle Push 3 Pedalboard LCD)', key: '⌥⇧P', info: 'Interactive Push 3 Pedalboard LCD & Control Surface Companion for pads, encoders, pedalboard FX, and looper.', kw: ['push', 'push 3', 'push3', 'control surface', 'companion', 'pedalboard', 'controller'], chip: 'Open Push 3' },
    { id: 'hypnojam', name: 'HypnoJam (MRT3 AI Bandmate)', where: 'Top bar -> Create -> AI Jam Track (HypnoJam)…', key: '', info: 'Magenta RealTime 3 accompaniment via mrt.cpp v0.5.0 (Apple Silicon Metal, Windows CUDA/Vulkan, Linux Vulkan) with optional Silent Guide Track routing. Install the 1.9 GB engine in Setup -> Extras.', kw: ['hypnojam', 'mrt3', 'magenta', 'jam track', 'bandmate', 'accompaniment', 'silent guide'], chip: 'Open HypnoJam' },
    { id: 'stems', name: 'AI Stem Separation', where: 'Right-click any audio clip in Arrangement -> Separate Stems (4-Stem / 6-Stem / Vocals)', key: '', info: 'Splits an audio clip into color-coded Drums, Bass, Vocals, Guitar, Piano, and Other tracks in one undo step.', kw: ['stem', 'stems', 'stem split', 'separate stems', 'extract vocals', 'isolate drums', 'demucs'], chip: 'Separate stems' },
    { id: 'time_travel', name: 'Time Travel', where: 'Top bar -> Tools ▾ -> Time Travel — Versions & Milestones…', key: '', info: 'Go back to any saved moment, hear it before you restore it, or branch a new version of the song.', kw: ['time travel', 'milestone', 'versions', 'restore', 'branch', 'snapshot history'], chip: 'Open Time Travel' },
    { id: 'amp_studio', name: 'Amp & Tone Studio', where: 'Top bar -> Tools ▾ -> Amp & Tone Studio…', key: '', info: 'Amps, cabs and pedals for guitar and bass, plus tone match to a recording you love.', kw: ['amp', 'tone match', 'tone studio', 'cab', 'pedal', 'guitar tone'], chip: 'Open Amp & Tone Studio' },
    { id: 'collab', name: 'Share & Mobile Collab', where: 'Top bar -> Tools ▾ -> Share & Mobile Collab…', key: '', info: 'Bandmates on your Wi-Fi hear the song on their phone, mute parts to practise and leave notes. Recording on the phone needs a collab site and its host key; those takes arrive as new tracks.', kw: ['share', 'collab', 'bandmate', 'overdub', 'invite'], chip: 'Share link with bandmate' },
    { id: 'voice_convert', name: 'Voice Convert', where: 'Top bar -> Tools ▾ -> Voice Convert…', key: '', info: 'Hear your vocal in another voice on a new track. Needs a voice converter installed on this computer.', kw: ['voice convert', 'another voice', 'change singer'], chip: 'Open Voice Convert' },
    { id: 'human_feel', name: 'Human Feel Profile', where: 'Top bar -> Tools ▾ -> Human Feel Profile… (or the heart button in the Assistant bar)', key: '', info: 'Choose how much of your timing and dynamics the AI keeps, and see what it has learned from your feedback.', kw: ['human feel', 'feel profile', 'keep my timing'], chip: 'Open Human Feel Profile' },
    { id: 'slice_midi', name: 'Basic Pitch Audio-to-MIDI', where: 'Right-click any audio clip -> Slice to MIDI / Audio → Melody, Harmony, Drums (or Bottom Clip Editor)', key: '', info: 'Converts audio clips into editable MIDI notes on a new MIDI track in one undo step.', kw: ['audio to midi', 'audio-to-midi', 'basic pitch', 'slice to midi', 'convert to midi', 'transcribe'], chip: 'Audio to MIDI' },
    { id: 'arranger', name: 'Arranger (Best Loops -> Session)', where: 'Arrangement toolbar -> Arranger button (or ⌘K -> Arrange loops)', key: '', info: 'Finds your best bar-aligned 2/4/8-bar loops grouped by Verse/Chorus/Bridge and sends them to Session view.', kw: ['arranger', 'best loops', 'find loops', 'takes to session'], chip: 'Open Arranger' },
    { id: 'groove_drummer', name: 'Groove Drummer', where: 'Devices / Library -> Groove Drummer', key: '', info: 'Interactive drum pattern & groove designer with swing, fills, and MIDI export.', kw: ['groove drummer', 'drum machine', 'drummer', 'drum pattern', 'beat maker'], chip: 'Open Groove Drummer' },
    { id: 'midi_freeze', name: 'MIDI Track Freeze', where: 'Right-click a MIDI/instrument track header -> Freeze Track / Unfreeze Track', key: '', info: 'Freezes heavy MIDI tracks to audio to save CPU while keeping the original MIDI editable upon unfreeze.', kw: ['freeze', 'midi freeze', 'unfreeze', 'save cpu'], chip: '' },
    { id: 'clip_editor', name: 'Clip Editor & Bottom Device Rack', where: 'Select a clip -> Bottom panel (View -> Toggle Bottom Device Rack)', key: '⌘⌥P', info: 'Edit Clip Gain (dB), Clip Mute, Fades, Warp, and track insert devices.', kw: ['clip editor', 'clip gain', 'clip mute', 'devices', 'device rack', 'bottom panel'], chip: 'Show devices' },
    { id: 'library', name: 'Library Browser', where: 'Top bar -> Library button (or View -> Toggle Library Browser; ⌘F to search)', key: '⌘⌥B', info: 'Browse and drag instruments, effects, samples, and plug-ins onto tracks.', kw: ['library', 'browser', 'plugins', 'samples', 'instruments', 'effects'], chip: 'Show library' },
    { id: 'settings', name: 'Studio Settings', where: 'Top bar -> Settings button (or Options -> Audio, MIDI & Plug-In Settings…)', key: '⌘,', info: 'Audio Interface, Buffer/Latency, Headphone Cue, MIDI & Control Surfaces, and Plug-In Scanner.', kw: ['settings', 'audio interface', 'buffer', 'latency', 'sample rate', 'midi settings', 'plugin scanner'], chip: 'Open Settings' },
    { id: 'templates', name: 'Session Templates', where: 'Top bar -> File -> New from Template…', key: '', info: 'Start from Empty, Band, Vocal + Beat, Electronic, or Podcast templates, or save your default template.', kw: ['template', 'templates', 'starter', 'podcast'], chip: 'Open Templates' },
    { id: 'shortcuts', name: 'Keyboard Shortcuts', where: 'Top bar -> ? button (or Help -> Keyboard Shortcuts)', key: '?', info: 'View all Studio keyboard shortcuts and change keymaps.', kw: ['shortcuts', 'hotkeys', 'keyboard', 'keybindings'], chip: 'Open Shortcuts' },
    { id: 'tour', name: 'Guided Interactive Tour', where: 'Top bar -> Tour button (or Help -> Guided Interactive Tour)', key: '', info: 'Interactive on-screen walkthroughs: First look, Edit a region, Mix, Scan and review, Ask the Assistant, Save and export.', kw: ['tour', 'guided tour', 'walkthrough', 'tutorial'], chip: 'Open Tour' },
    { id: 'theme_zoom', name: 'Themes, Colors & UI Zoom', where: 'Top bar -> Theme button (⇧T) & UI Zoom button / View -> UI Zoom: Reset (⌘0)', key: '⇧T', info: 'Pick from 12 themes + 6 color schemes or adjust UI Zoom from 70% to 130%.', kw: ['theme', 'dark mode', 'light mode', 'color', 'zoom', 'text size'], chip: 'Open Theme' },
    { id: 'setup_tabs', name: 'Setup, Wiki, Teacher, Store, Workshop, Songs & Preferences', where: 'Top navigation bar -> Songs | Preferences | Wiki | Teacher | Workshop | Store | Setup', key: '', info: 'Access Setup Wizard, Production Wiki, Step-by-Step Teacher, free Store plug-ins/soundpacks, and Workshop.', kw: ['setup', 'wiki', 'teacher', 'store', 'workshop', 'songs', 'preferences', 'prefs', 'free plugins'], chip: 'Open Setup' },
  ];

  const HELP_STOP = { a: 1, an: 1, and: 1, are: 1, button: 1, can: 1, do: 1, find: 1, for: 1, get: 1, how: 1, i: 1, in: 1, is: 1, it: 1, me: 1, menu: 1, my: 1, of: 1, on: 1, open: 1, or: 1, please: 1, see: 1, shortcut: 1, show: 1, the: 1, to: 1, use: 1, what: 1, where: 1, which: 1, with: 1, you: 1 };
  function localStudioHelp(text) {
    const q = String(text || '').toLowerCase().trim();
    const isQuestion = /^(where\b|how\s+(do|can|to)\b|what\s+(is|are|does)\b|which\s+menu|find\s+(the\s+)?(button|menu|setting|tool)|shortcut\s+for\b)/i.test(q) || /\?\s*$/.test(q);
    if (!isQuestion) return null;
    if (/what.*(wrong|fix)|what needs/.test(q)) return null;
    const rawToks = q.split(/[^a-z0-9.+-]+/).filter((w) => w.length > 1);
    const toks = rawToks.filter((w) => !HELP_STOP[w]);
    const useToks = toks.length ? toks : rawToks;
    const scored = [];
    for (let i = 0; i < STUDIO_GUIDE_INDEX.length; i++) {
      const it = STUDIO_GUIDE_INDEX[i];
      let sc = 0;
      const nm = it.name.toLowerCase();
      const wh = it.where.toLowerCase();
      const inf = it.info.toLowerCase();
      for (let j = 0; j < it.kw.length; j++) {
        const kw = it.kw[j];
        if (q.indexOf(kw) >= 0) sc += 24;
      }
      for (let j = 0; j < useToks.length; j++) {
        const t = useToks[j];
        if (it.kw.indexOf(t) >= 0) sc += 18;
        else if (it.kw.some((k) => k.indexOf(t) >= 0)) sc += 10;
        if (nm.indexOf(t) >= 0) sc += 14;
        if (wh.indexOf(t) >= 0) sc += 6;
        if (inf.indexOf(t) >= 0) sc += 5;
      }
      if (sc > 0) scored.push({ sc: sc, it: it });
    }
    if (!scored.length) return null;
    scored.sort((a, b) => b.sc - a.sc);
    const hypnoJamReady = !!(HX.hypnoJam && typeof HX.hypnoJam.canPlay === 'function' && HX.hypnoJam.canPlay());
    const top = scored.slice(0, 3).map((x) => x.it);
    const html = top.map((it) => '<b>' + HX.esc(it.name) + '</b>' + (it.key ? ' (<code>' + HX.esc(it.key) + '</code>)' : '')
      + '<br><b>Where:</b> ' + HX.esc(it.where) + '<br>' + HX.esc(it.info)).join('<br><br>');
    const chips = top.map((it) => (it.id === 'hypnojam' && !hypnoJamReady ? '' : it.chip)).filter(Boolean);
    return { say: html, chips: chips.length ? chips : starterChips().slice(0, 4) };
  }

  function localStudioCommand(text) {
    const q = String(text || '').toLowerCase().trim();
    const runUi = (action, params, summary, extraChips) => {
      executeAssistantUiAction({ action: action, params: params, summary: summary });
      return { say: HX.esc(summary) + '.', chips: extraChips };
    };

    /* Layout modes */
    if (/\b(switch|change|go|set|enable|turn\s+on|use)\b.*\b(simple|beginner|easy|basic)\s*(mode|layout|view)?\b|^(simple\s*mode|beginner\s*mode)$/i.test(q)) {
      return runUi('set_layout_mode', { mode: 'simple' }, 'Switched to Simple Mode', ['Switch to Advanced mode', 'New project', 'Open existing session']);
    }
    if (/\b(switch|change|go|set|enable|turn\s+on|use)\b.*\b(advanced|pro|full|expert)\s*(mode|layout|view)?\b|^(advanced\s*mode|pro\s*mode)$/i.test(q)) {
      return runUi('set_layout_mode', { mode: 'advanced' }, 'Switched to Advanced Mode', ['Switch to Simple mode', 'Open Mixer', 'Open Modular Rack']);
    }

    /* DAW Emulator layouts */
    if (/\b(gb(?:-style)?|home\s*studio)\b/i.test(q) && /\b(switch|emulator|layout|style|mode|use|set|change)\b|^gb(?:-style)?$/i.test(q)) {
      return runUi('set_emulator', { emulator: 'gb' }, 'Switched to GB-style layout', ['Switch to HypnoDAW Native', 'Switch to Logic-style', 'Switch to Ableton']);
    }
    if (/\b(logic(?:-style)?)\b/i.test(q) && /\b(switch|emulator|layout|style|mode|use|set|change)\b|^logic(?:-style)?$/i.test(q)) {
      return runUi('set_emulator', { emulator: 'logic' }, 'Switched to Logic-style layout', ['Switch to HypnoDAW Native', 'Switch to GB-style', 'Switch to PT-style']);
    }
    if (/\b(pt(?:-style)?|pt\s+studio)\b/i.test(q) && /\b(switch|emulator|layout|style|mode|use|set|change)\b|^pt(?:-style)?$/i.test(q)) {
      return runUi('set_emulator', { emulator: 'pt' }, 'Switched to PT-style layout', ['Switch to HypnoDAW Native', 'Switch to Logic-style', 'Switch to Ableton']);
    }
    if (/\b(ableton|live\s*12)\b/i.test(q) && /\b(switch|emulator|layout|style|mode|use|set|change)\b|^ableton$/i.test(q)) {
      return runUi('set_emulator', { emulator: 'ableton' }, 'Switched to Ableton Live layout', ['Switch to HypnoDAW Native', 'Switch to GB-style', 'Open Session']);
    }
    if (/\b(hypno(?:daw|mix)\s+native|default\s+(emulator|layout|daw\s+layout)|native\s+layout)\b/i.test(q)) {
      return runUi('set_emulator', { emulator: 'default' }, 'Switched to HypnoDAW Native layout', ['Switch to GB-style', 'Switch to Logic-style', 'Switch to Ableton']);
    }

    /* Human-first studio tools: each phrase opens the tool, nothing is changed by saying it */
    const tools = HX.studioTools;
    if (tools) {
      const open = (id, arg, say) => { tools[id](arg); return { say: say }; };
      const role = (/\b(bass|drums?|guitar|keys|synth|percussion)\b/.exec(q) || [])[1];
      if (role && /\b(match|add|write)\b.*\bmy\s+(groove|feel|timing|playing)\b/.test(q)) return open('matchPart', role === 'drum' ? 'drums' : role, 'Opened a new ' + role + ' part that follows your groove. It lands on new take lanes; your takes stay as they are.');
      if (/\bexplode\b.*\bdrums?\b|\bsplit\b.*\bdrums?\b.*\b(stems?|pieces|kit)\b|\bdeep\s+stems?\b/.test(q)) return open('deepStems', 'drums', 'Opened deep stem separation. The pieces go on new tracks and your clip stays as it is.');
      if (/\btone[\s-]?match|\b(amp|tone)\s+(and|&)?\s*(tone\s+)?studio\b/.test(q)) return open('ampStudio', undefined, 'Opened Amp &amp; Tone Studio.');
      if (/\bsave\b.*\bmilestone\b/.test(q)) return open('saveMilestone', undefined, 'Saving a Time Travel milestone of this moment.');
      if (/\btime\s*travel\b/.test(q)) return open('timeTravel', undefined, 'Opened Time Travel.');
      if (/\bshare\b.*\b(link|bandmate|band)\b|\bsend\b.*\blink\b|\bmobile\s+collab\b/.test(q)) return open('collab', undefined, 'Opened Share &amp; Mobile Collab.');
      if (/\bvoice\s+conver|\bin\s+another\s+voice\b/.test(q)) return open('voiceConvert', undefined, 'Opened Voice Convert.');
      if (/\bopen\s+auto-?mix\b/.test(q)) return open('automixGenres', undefined, 'Opened Auto-Mix &amp; Master Genres.');
      if (/\bhuman\s+feel\b/.test(q)) return open('humanFeel', undefined, 'Opened your Human Feel Profile.');
    }

    /* Voice & Read Aloud */
    if (/\b(turn\s+on|enable|start)\s+(read(\s+replies)?\s+aloud|spoken\s+replies|tts)\b/i.test(q)) {
      return runUi('voice', { command: 'speak_on' }, 'Turned Read Replies Aloud on', ['Turn off read aloud']);
    }
    if (/\b(turn\s+off|disable|mute|stop)\s+(read(\s+replies)?\s+aloud|spoken\s+replies|tts)\b/i.test(q)) {
      return runUi('voice', { command: 'speak_off' }, 'Turned Read Replies Aloud off', ['Turn on read aloud']);
    }
    if (/\b(start|enable|turn\s+on)\s+voice(\s+mode)?\b|^voice\s+mode$/i.test(q)) {
      return runUi('voice', { command: 'start' }, 'Started Voice Mode');
    }
    if (/\b(stop|disable|turn\s+off)\s+voice(\s+mode)?\b/i.test(q)) {
      return runUi('voice', { command: 'stop' }, 'Stopped Voice Mode');
    }

    /* Files & Project Dialogs (offline user-typed demo commands only) */
    if (/^(create\s+(a\s+)?)?(new\s+project|start\s+(a\s+)?new\s+(project|song))$/i.test(q) || /\b(create|start|make|open)\s+(a\s+)?new\s+project\b/i.test(q)) {
      if (typeof HX.startQuickNewProject === 'function') HX.startQuickNewProject();
      else if (typeof HX.openNewSetDialog === 'function') HX.openNewSetDialog();
      return { say: 'Started New Project.', chips: ['Open existing session', 'Open Templates'] };
    }
    if (/\b(new\s+set(\s+dialog)?)\b/i.test(q)) {
      return runUi('open_dialog', { dialog: 'new_set_dialog' }, 'Opened New Set dialog');
    }
    if (/\b(open\s+(an?\s+)?(existing\s+)?(session|project|set)|scan\s+(local\s+)?projects|find\s+(my\s+)?projects)\b/i.test(q)) {
      return runUi('open_dialog', { dialog: 'open_session' }, 'Opened Open Existing Session (Scan Local Projects)');
    }
    if (/\b(open\s+)?import\s+(a\s+)?(project|als|band|logicx|rpp|dawproject)\b/i.test(q)) {
      return runUi('open_dialog', { dialog: 'import_project' }, 'Opened Import Project');
    }
    if (/\b(open\s+)?export(\s+(audio|stems|mix|dialog))?$/i.test(q) || /^(export|bounce\s+mix)$/i.test(q)) {
      return runUi('open_dialog', { dialog: 'export' }, 'Opened Export Audio / Stems (⇧⌘R)');
    }
    if (/\b(open|show)\s+(studio\s+|audio\s+|midi\s+)?settings\b|^settings$/i.test(q)) {
      return runUi('open_dialog', { dialog: 'settings' }, 'Opened Studio Settings (⌘,)');
    }
    if (/\b(open|show)\s+(keyboard\s+)?shortcuts\b|^shortcuts$/i.test(q)) {
      return runUi('open_dialog', { dialog: 'shortcuts' }, 'Opened Keyboard Shortcuts (?)');
    }
    if (/\b(open|show|new\s+from)\s+templates?\b|^templates$/i.test(q)) {
      return runUi('open_dialog', { dialog: 'templates' }, 'Opened Session Templates');
    }
    if (/^connect\s+(an?\s+|the\s+)?(free\s+)?(google\s+)?ai$/i.test(q.trim())) {
      openQuickAiCard();
      return { say: 'Here is how to connect an AI. Google’s has a free plan. Every program and plan is in <b>Setup</b>.' };
    }
    if (/\b(open|start|show)\s+(the\s+)?(guided\s+)?tour\b|^tour$/i.test(q)) {
      return runUi('open_dialog', { dialog: 'tour' }, 'Opened Guided Interactive Tour');
    }
    if (/\b(open|show|run)\s+(the\s+)?setup(\s+wizard)?\b|^setup$/i.test(q)) {
      return runUi('open_dialog', { dialog: 'setup' }, 'Opened Setup Wizard');
    }
    if (/\b(open|launch|start)\s+(hypnojam|mrt3|ai\s+jam)\b|^hypnojam$/i.test(q)) {
      return runUi('open_dialog', { dialog: 'hypnojam' }, 'Opened HypnoJam (MRT3)');
    }
    if (/\b(separate\s+stems|stem\s+split|split\s+stems|open\s+stem\s+sep\w*)\b/i.test(q)) {
      return { say: 'Right-click any audio clip in Arrangement -> <b>Separate Stems</b> (or use <b>Tools ▾ -> AI Stem Separation</b>).' };
    }
    if (/\b(audio\s*(to|->|→)\s*midi|slice\s+to\s+midi|basic\s+pitch)\b/i.test(q)) {
      return { say: 'Right-click any audio clip -> <b>Slice to MIDI</b> / Audio-to-MIDI (or use <b>Tools ▾ -> Audio-to-MIDI</b>).' };
    }
    if (/^(open|show)\s+arranger$/i.test(q)) {
      return runUi('open_dialog', { dialog: 'arranger' }, 'Opened Arranger');
    }
    if (/\b(open|show)\s+groove\s+drummer\b|^groove\s+drummer$/i.test(q)) {
      return runUi('open_dialog', { dialog: 'groove_drummer' }, 'Opened Groove Drummer');
    }
    if (/\b(run|open|build|create)\s+auto\s*scenes\b|^auto\s*scenes$/i.test(q)) {
      return runUi('set_view', { view: 'session' }, 'Switched to Session view (click ✦ Auto Scenes in the toolbar)');
    }
    if (/\b(open|show)\s+(theme|themes|colors)(\s+picker|\s+menu)?\b/i.test(q)) {
      return runUi('open_dialog', { dialog: 'theme' }, 'Opened Theme & Colors (⇧T)');
    }

    /* Views */
    const viewVerb = /\b(open|show|switch\s+to|go\s+to)\b/i.test(q);
    if ((viewVerb && /\b(modular(\s+rack)?|eurorack)\b/i.test(q)) || /^modular(\s+rack)?$/i.test(q)) {
      return runUi('set_view', { view: 'modular' }, 'Opened the Modular Rack');
    }
    if ((viewVerb && /\b(remix(\s+mode|\s+view)?|(song\s+)?remixer)\b/i.test(q)) || /^(remix\s+mode|(song\s+)?remixer)$/i.test(q)) {
      return runUi('set_view', { view: 'remix' }, 'Switched to Remix Mode (⌘8)');
    }
    if ((viewVerb && /\b(looper|loop\s+station)\b/i.test(q)) || /^(looper|loop\s+station)$/i.test(q)) {
      return runUi('set_view', { view: 'looper' }, 'Switched to 32-Track Loop Station (⌘9)');
    }
    if ((viewVerb && /\b(dj(\s+mode|\s+view)?|entrancer)\b/i.test(q)) || /^dj(\s+mode|\s+view)?$/i.test(q)) {
      return runUi('set_view', { view: 'dj' }, 'Switched to DJ Mode (⌘6)');
    }
    if ((viewVerb && /\b(control\s+surface(\s+companion)?|push\s*3)\b/i.test(q)) || /^(control\s+surface|push\s*3)$/i.test(q)) {
      return runUi('set_view', { view: 'controller' }, 'Switched to Control Surface Companion (⌥⇧P)');
    }
    if ((viewVerb && /\bmixer(\s+view)?\b/i.test(q)) || /^mixer(\s+view)?$/i.test(q)) {
      return runUi('set_view', { view: 'mixer' }, 'Switched to Mixer view (⌘3)');
    }
    if ((viewVerb && /\bsession(\s+view)?\b/i.test(q) && !/existing|open\s+session/.test(q)) || /^session(\s+view)?$/i.test(q)) {
      return runUi('set_view', { view: 'session' }, 'Switched to Session view (⌘2)');
    }
    if ((viewVerb && /\barrange(ment)?(\s+view)?\b/i.test(q) && !/loops?/.test(q)) || /^arrange(ment)?(\s+view)?$/i.test(q)) {
      return runUi('set_view', { view: 'arrange' }, 'Switched to Arrangement view (⌘1)');
    }
    if ((viewVerb && /\breview(\s+view)?\b/i.test(q)) || /^review(\s+view)?$/i.test(q)) {
      return runUi('set_view', { view: 'review' }, 'Switched to Review view (⌘4)');
    }
    if ((viewVerb && /\brecord\s+view\b/i.test(q)) || /^record\s+view$/i.test(q)) {
      return runUi('set_view', { view: 'record' }, 'Switched to Record view (⌘5)');
    }

    /* Panels */
    const panelAct = q.match(/\b(show|hide|toggle|open|close)\s+(the\s+)?(library|browser|devices?|device\s+rack|clip\s+editor|assistant|push\s*3(\s+lcd|\s+pedalboard)?)\b/i);
    if (panelAct) {
      const verb = panelAct[1].toLowerCase();
      const target = panelAct[3].toLowerCase();
      const panel = /lib|browser/.test(target) ? 'browser' : /dev|clip/.test(target) ? 'devices' : /push/.test(target) ? 'push3' : 'assistant';
      const params = { panel: panel };
      if (verb === 'show' || verb === 'open') params.visible = true;
      else if (verb === 'hide' || verb === 'close') params.visible = false;
      const label = panel === 'browser' ? 'Library Browser' : panel === 'devices' ? 'Device / Clip Rack' : panel === 'push3' ? 'Push 3 Pedalboard LCD' : 'AI Assistant';
      return runUi('toggle_panel', params, (params.visible === true ? 'Showed ' : params.visible === false ? 'Hid ' : 'Toggled ') + label);
    }

    /* App Tabs */
    const tabMatch = q.match(/\b(open|show|go\s+to)\s+(the\s+)?(songs|preferences|prefs|wiki|teacher|store|workshop)\b/i);
    if (tabMatch) {
      const raw = tabMatch[3].toLowerCase();
      const tb = raw === 'preferences' ? 'prefs' : raw === 'teacher' ? 'teach' : raw;
      return runUi('open_app_tab', { tab: tb }, 'Opened ' + raw.charAt(0).toUpperCase() + raw.slice(1));
    }

    /* Theme & Zoom */
    if (/\b(light|daylight)\s+(mode|theme)\b/i.test(q)) return runUi('set_theme', { theme: 'light' }, 'Switched theme to Crisp Daylight');
    if (/\b(dark|studio\s+dark)\s+(mode|theme)\b/i.test(q)) return runUi('set_theme', { theme: 'dark' }, 'Switched theme to Studio Dark');
    if (/\btoggle\s+theme\b/i.test(q)) return runUi('set_theme', { theme: 'toggle' }, 'Toggled light/dark theme');
    if (/\bzoom\s+in\b/i.test(q)) return runUi('zoom', { command: 'in' }, 'Zoomed in');
    if (/\bzoom\s+out\b/i.test(q)) return runUi('zoom', { command: 'out' }, 'Zoomed out');
    if (/\breset\s+(ui\s+)?zoom\b/i.test(q)) return runUi('zoom', { command: 'reset' }, 'Reset UI zoom to 100%');
    if (/\bzoom\s+(to\s+)?fit\b/i.test(q)) return runUi('zoom', { command: 'fit' }, 'Zoomed arrangement to fit');

    /* Offline Demo Transport & History (user-typed local commands only; never via server studio_ui_action) */
    if (/^(record|start\s+recording|toggle\s+record)$/i.test(q)) {
      if (typeof HX.toggleRecord === 'function') HX.toggleRecord();
      else if (typeof HX.toggleRec === 'function') HX.toggleRec();
      return { say: 'Toggled recording (F9).' };
    }
    if (/^(toggle\s+)?(metronome|click)(\s+on|\s+off)?$/i.test(q)) {
      if (typeof HX.toggleMetro === 'function') HX.toggleMetro();
      return { say: 'Toggled metronome (K).' };
    }
    if (/^(toggle\s+)?loop(\s+playback|\s+on|\s+off)?$/i.test(q)) {
      if (typeof HX.toggleLoop === 'function') HX.toggleLoop();
      return { say: 'Toggled loop playback (L).' };
    }
    if (/^(toggle\s+)?follow(\s+playhead)?$/i.test(q)) {
      if (HX.arrange && typeof HX.arrange.toggleFollow === 'function') HX.arrange.toggleFollow();
      return { say: 'Toggled follow playhead (F).' };
    }
    if (/^(redo|redo\s+(that|last))$/i.test(q)) {
      if (!S.future || !S.future.length) return { say: 'There is nothing to redo yet.' };
      if (typeof HX.redo === 'function') HX.redo();
      return { say: 'Redid last change (⇧⌘Z).' };
    }
    return null;
  }

  /* A real song and no AI connected: only plain requests about a track are understood here, and it says so */
  const WANTS_AI = 'No AI is connected yet, so I only understand plain requests about a track: louder, quieter, mute or solo. With an AI connected you can ask in your own words.';
  function noAiYet() {
    const t = S.session && (S.session.tracks || [])[0], name = t && t.name.toLowerCase();
    return { say: WANTS_AI, chips: ['Connect an AI', ...(name ? ['Turn the ' + name + ' down 2 dB'] : []), 'Scan the mix'] };
  }
  /* No AI is there to do it, but the app has a tool that needs none: it is named, with buttons that open it. Every chip is a
     phrase localStudioCommand knows. null: not a wish we have a tool for. */
  const PART_ROLES = { drum: 'drums', drums: 'drums', drummer: 'drums', beat: 'drums', beats: 'drums', bass: 'bass', bassline: 'bass', guitar: 'guitar', guitars: 'guitar', keys: 'keys', piano: 'keys', organ: 'keys', synth: 'synth', synths: 'synth', percussion: 'percussion', shaker: 'percussion' };
  function toolForWish(q) {
    if (/^what\s+(can|does|do)\s+(you|it|i|this(\s+(app|program|thing))?|hypnodaw|the\s+app)\s+(do|make)\b/.test(q) && typeof window !== 'undefined' && typeof window.openWhatItCanDo === 'function') {
      window.openWhatItCanDo();
      return { say: 'This is what HypnoDAW can do. The buttons open each part.' };
    }
    if (/^(where|how|which|what|find|shortcut)\b/.test(q) || /\b(un)?mute|\bsolo\b/.test(q) || louderOrQuieter(q)) return null;
    const tool = (say, chips) => ({ say: 'No AI is connected yet, so I can not do this for you. You can do it yourself without one: ' + say, chips: [...chips, 'Connect an AI'] });
    if (/\bremix/.test(q)) return tool('Remix Mode is where a song or a clip becomes a new version.', ['Open Remix Mode']);
    const verb = '\\b(?:add|write|create|compose|generate|make|give|want|need|put|play|get)\\b';
    if (new RegExp(verb + '.*\\b(?:reverb|echo|delay|compressor|compression|eq|effects?)\\b').test(q)) return tool('click the track, then choose an effect in the Devices panel at the bottom.', ['Show devices']);
    const part = new RegExp(verb + '(?: (?!the\\b|my\\b|to\\b|in\\b|on\\b|for\\b|with\\b|of\\b)[a-z-]+){0,4} (' + Object.keys(PART_ROLES).join('|') + ')\\b').exec(q);
    if (part) {
      const role = PART_ROLES[part[1]];
      return tool('choose a style, press Regenerate Selection, and add the take you like. It comes on its own new track.'
        + (role === 'drums' ? ' Or let Groove Drummer play a beat.' : ''), ['Add ' + role + ' to my groove', ...(role === 'drums' ? ['Open Groove Drummer'] : [])]);
    }
    if (/\bmaster(ing|ed)?\b|\bmix (it|this|my|the)\b|\bsounds? (better|good|great|professional|finished)\b/.test(q)) {
      return tool('Review finds what may need fixing, and you say yes or no to each fix. Auto-Mix &amp; Master adds gentle tone and compression for your style.', ['Open Review', 'Open Auto-Mix']);
    }
    return null;
  }
  /* "the drums are too loud", "less bass", "make the vocal quieter": which way, or 0 */
  function louderOrQuieter(q) {
    if (/\b(down|quieter|softer|lower|reduce|cut|too loud)\b/.test(q)) return -1;
    if (/\b(up|louder|raise|boost|too quiet|too soft)\b/.test(q)) return 1;
    const m = q.match(/^(?:(?:a )?(?:little|bit|lot|much) |i (?:want|need) |give me )?(more|less|too much|not enough|too little)(?: of)?(?: the)? ([a-z0-9 ]+?)(?: please)?$/);
    if (!m || /\b(on|in|for|to|from|with|at|the)\b/.test(m[2])) return 0;      /* "less reverb on the vocal" is not about how loud the vocal is */
    return m[1] === 'more' || m[1] === 'not enough' || m[1] === 'too little' ? 1 : -1;
  }

  function brain(text) {
    const q = text.toLowerCase().trim();
    const real = HX.mcp.connected;                           // the made-up answers below are for the demo song only
    const lead = T('Lead Vocal'), h1 = T('Harmony 1'), h2 = T('Harmony 2');
    const num = q.match(/(-?\d+(?:\.\d+)?)\s*(db|decibel)?/);

    if (/\blistener\b|\blisten to (my|the|this) (song|mix|track|bounce)\b|\bhear (my|the|this) (song|mix|track|bounce)\b/.test(q)) {
      const L = HX.listener ? HX.listener.state() : { configured: false };
      return {
        say: (L.configured ? 'Your Listener is <b>' + HX.esc(L.label) + '</b>. ' : 'No Listener is set up, so nothing here hears the song. ')
          + 'A scan measures the tracks on this computer. The Listener is an optional AI model that hears your bounce and writes notes by ear. It hears nothing until you ask, and first shows what would be sent. You find it in <b>Review</b>, under <b>Advanced</b>.',
        chips: ['Open Review', 'Scan the mix'],
      };
    }

    const wish = real && (/\?\s*$/.test(q) || /^(help me|what)\b/.test(q)) ? toolForWish(q) : null;   // "can you add drums?" asks for drums, not for a menu
    if (wish) return wish;
    const helpHit = localStudioHelp(text);
    if (helpHit) return helpHit;

    const cmdHit = localStudioCommand(text);
    if (cmdHit) return cmdHit;

    if (/^(help|what can you do|\?)/.test(q)) return { say: 'Ask me how to find any button or shortcut, ask me to open any view/tool/layout, or ask for a mix edit (always shown as an Approve / Cancel card):', chips: starterChips() };

    if (/^undo(\s+(that|last(\s+change)?))?$/i.test(q)) {
      const hst = S.history[S.history.length - 1];
      if (!hst) return { say: 'There is nothing to undo yet.' };
      if (typeof HX.undo === 'function') HX.undo();
      return { say: 'Undid <b>' + HX.esc(hst.label) + '</b>.' };
    }
    if (/^(play|start)\b/.test(q)) { HX.play(); return { say: 'Playing from ' + HX.bbtStr(HX.pos()).replace(/ /g, '') + '. (Transport is not a session change, so no card.)' }; }
    if (/^(stop|pause)\b/.test(q)) { HX.stop(); return { say: 'Stopped.' }; }

    if (/\b(arrange\s+loops?|arranger|find\s+(my\s+)?best\s+loops?|best\s+loops?.*session|put\s+(them|loops?).*session|takes?\s+to\s+session|loops?\s+(into|in|to)\s+session|scan\s+takes)\b/i.test(q)) {
      const tool = HX.assistantTools && HX.assistantTools['arrange loops'];
      const longCount = HX.arranger ? HX.arranger.defaultTrackIds().length : 0;
      const rowCount = (HX.arranger && HX.arranger.state && HX.arranger.state.rows) || 8;
      return {
        say: 'I can scan ' + (longCount ? '<b>' + longCount + '</b> track' + (longCount === 1 ? '' : 's') + ' with long takes' : 'your tracks') + ' using the <b>Arranger</b> (2/4/8-bar loops grouped by Verse, Chorus, Bridge…), then fill ' + rowCount + ' Session row' + (rowCount === 1 ? '' : 's') + ' in one undo step.',
        card: {
          title: 'Arrange loops → Session view',
          ops: [],
          note: 'Runs the same Arranger scan + Send to Session path (one undo step via ⌘Z).',
          action: async () => {
            if (!tool) return 'Arranger unavailable';
            const res = await tool.run({ switchView: true });
            return res && res.ok ? 'Sent ' + res.clipCount + ' loops into ' + res.sceneCount + ' Session scenes · one undo step (⌘Z)' : ((res && res.reason) || 'No loops found to send');
          },
        },
        after: 'Your loops are now in <b>Session</b> view (⌘2). Open the <b>Arranger</b> button on the Arrangement toolbar any time to audition or adjust rows.',
      };
    }

    /* The commands below work on the demo song's findings; those of a real song are heard, approved and put in the song in Review */
    if (real && /\bfindings?\b|\bapproved?\b.*\b(all|high|fix(es)?)\b|review summary/.test(q)) return { say: 'The findings of this song are in <b>Review</b>. There you approve or skip each one, and put the approved ones in the song.', chips: ['Open Review'] };
    const rvApi = HX.reviewApi;
    if (!real && rvApi && (S.findings || []).length) {
      const fs = S.findings;
      const numMatch = q.match(/(?:finding\s*#?|#)\s*(\d+)/i);
      const idx = numMatch ? (parseInt(numMatch[1], 10) - 1) : -1;
      if (/approve.*(all|high)|fix.*high/.test(q)) {
        const n = rvApi.approveHigh();
        return {
          say: n ? ('Approved <b>' + n + ' high-priority finding' + (n === 1 ? '' : 's') + '</b> in Review. Ready to write them into a new snapshot or keep inspecting:') : 'All high-priority findings are already handled.',
          chips: ['Apply approved findings', 'Summarize open findings'],
        };
      }
      if (/apply\s*(approved|findings|fixes)/.test(q)) {
        const n = rvApi.applyApproved();
        return {
          say: n ? ('Applied <b>' + n + ' approved fix' + (n === 1 ? '' : 'es') + '</b> into a new snapshot in Review.') : 'No findings are approved yet. Approve one or more findings first:',
          chips: n ? ['Summarize open findings'] : ['Approve all high-priority findings', 'Focus finding #1'],
        };
      }
      if (idx >= 0 && idx < fs.length) {
        const f = fs[idx];
        const tr = HX.track && HX.track(f.track);
        const tName = tr ? tr.name : 'Track';
        if (/approve/.test(q)) {
          rvApi.decide(idx, 'approved');
          return { say: 'Approved <b>#' + (idx + 1) + ' (' + HX.esc(f.title) + ')</b> on <b>' + HX.esc(tName) + '</b>.', chips: ['Apply approved findings', 'Focus finding #' + Math.min(fs.length, idx + 2), 'Summarize open findings'] };
        }
        if (/skip|dismiss|ignore/.test(q)) {
          rvApi.decide(idx, 'skipped');
          return { say: 'Skipped <b>#' + (idx + 1) + ' (' + HX.esc(f.title) + ')</b>.', chips: ['Focus finding #' + Math.min(fs.length, idx + 2), 'Summarize open findings'] };
        }
        if (/a\s*\/?\s*b|audition/.test(q)) {
          const ab = rvApi.toggleAB(idx);
          return { say: 'Switched finding <b>#' + (idx + 1) + '</b> to <b>' + (ab === 'B' ? 'B · with fix' : 'A · original') + '</b> in Review.', chips: ['A/B finding #' + (idx + 1), 'Approve finding #' + (idx + 1), 'Skip finding #' + (idx + 1)] };
        }
        rvApi.select(idx);
        return {
          say: '<b>Finding #' + (idx + 1) + ' · ' + HX.esc(tName) + '</b> (' + HX.esc(f.sev) + ', ' + HX.esc(f.status) + '): ' + HX.esc(f.detail) + '<br><b>Proposed fix:</b> ' + HX.esc(f.fix.label) + ' (' + f.fix.amount + ' ' + HX.esc(f.fix.unit) + ').',
          chips: ['Approve finding #' + (idx + 1), 'A/B finding #' + (idx + 1), 'Skip finding #' + (idx + 1)],
        };
      }
      if (/summarize.*finding|open finding|list.*finding|review summary/.test(q)) {
        const open = fs.filter((f) => f.status === 'open');
        const hi = open.filter((f) => f.sev === 'high');
        const med = open.filter((f) => f.sev === 'med');
        const low = open.filter((f) => f.sev === 'low');
        const topList = open.slice(0, 4).map((f) => '• <b>#' + (fs.indexOf(f) + 1) + '</b> [' + f.sev + '] ' + HX.esc(f.title)).join('<br>');
        return {
          say: '<b>Review Summary</b>: ' + open.length + ' open finding' + (open.length === 1 ? '' : 's') + ' (' + hi.length + ' high, ' + med.length + ' medium, ' + low.length + ' low).' + (topList ? '<br>' + topList : ' Everything has been reviewed!'),
          chips: open.length ? ['Focus finding #' + (fs.indexOf(open[0]) + 1), 'Approve all high-priority findings', 'Rescan mix'] : ['Apply approved findings'],
        };
      }
    }

    if (/scan|review|what.*(wrong|fix)|check the mix|mix check/.test(q)) {
      return { say: 'A scan saves the session first, then checks vocal level line to line, harmony balance, comp edges, pitch against the chord, stack timing, masking, noise and true peak after AAC. It changes nothing by itself.', card: { title: 'Save the session and scan', ops: [], note: HX.mcp.connected ? 'Saves the session, then runs the HypnoMix scan. Opens Review.' : 'Saves the session, then runs the HypnoMix scan (a demo here: nothing is really saved). Opens Review.', action: async () => { HX.runScan(true); return 'Scanning · see Review'; } }, after: 'Findings are in <b>Review</b> (⌘4). Each one has A/B, Approve, Skip and Change; approved fixes go into one new snapshot.' };
    }
    if (/line to line|vocal level|levels? (of|on) the (lead|vocal)|vocallevel/.test(q)) {
      if (HX.mcp.connected) {
        const n = (S.findings || []).length;
        return { say: S.scanned ? 'This session has ' + n + ' scan finding' + (n === 1 ? '' : 's') + ' in <b>Review</b> (⌘4). Open Review to inspect measured vocal levels.' : 'I have not measured the vocal level on this session yet. Run a scan in <b>Review</b> (⌘4) to check the vocal level line to line.' };
      }
      const o = clipOp(lead, 'Verse 2 B', 2.5);
      if (!o) return { say: 'I looked for a quiet clip on the lead and found none to lift in this session, so there is nothing to change. The scan in Review checks the vocal level line to line.' };
      return { say: 'Line to line, the lead is even except <b>Verse 2 B</b>, which sits about 2.8 dB under the song median. I would lift only that clip, on your comp, and leave the rest alone.', card: { title: 'Even out the lead in verse 2', ops: [o], note: 'Clip gain only; no compression, no re-render.' }, reads: [lead && { tool: 'track_get_regions', args: { id: lead.id }, label: 'track_get_regions ' + lead.name }].filter(Boolean) };
    }
    if (/(lead|vocal|vox).*(forward|louder|\bup\b|buried|\bsit|front|quiet(?!er)|lost)|(louder|forward|up).*(lead|vocal|vox)/.test(q)) {
      if (HX.mcp.connected) {
        if (!lead) return { say: 'I have not measured the vocal balance on this session yet. Run a scan in <b>Review</b> (⌘4) to check it.' };
        return { say: 'I have not measured the vocal balance on this session yet — run a scan in <b>Review</b> (⌘4) for measured levels, or I can lift <b>' + HX.esc(lead.name) + '</b> by 1.5 dB now.', card: { title: 'Bring ' + lead.name + ' forward', ops: [fader(lead, lead.faderDb + 1.5)] }, reads: [readTrack(lead)].filter(Boolean) };
      }
      const ops = [fader(lead, lead.faderDb + 1.5)];
      const hc = clipOp(h1, 'Chorus 1 hi', -2.4); if (hc) ops.push(hc);
      return { say: 'The lead is about 1.5 dB shy of the band in the choruses. I would lift its fader 1.5 dB. Harmony 1 already overshadows the lead in Chorus 1, so I would pull just that clip down to sit 1.5 dB under the melody; the other harmonies are fine and stay put.', card: { title: 'Bring the lead forward', ops }, reads: [readTrack(lead), readTrack(h1), readTrack(h2)].filter(Boolean) };
    }
    if (!real && /reverb|space|wet|depth|ambien|room/.test(q)) {
      const rv = HX.allTracks().find((t) => t.isReturn);
      const ops = [sendOp(h1, h1.sends[0].db + 3), sendOp(h2, h2.sends[0].db + 3), sendOp(lead, lead.sends[0].db + 1.5)];
      const d = rv && devOp(rv, 'ACE Reverb', 'Decay', 2.8); if (d) ops.push(d);
      return { say: 'More space without washing out the words: more send on both harmonies, a touch on the lead, and a slightly longer tail on the Reverb return.', card: { title: 'More space on the harmonies', ops }, reads: [readTrack(h1), readTrack(h2), readTrack(rv)].filter(Boolean) };
    }
    if (!real && /wid|stereo|pan/.test(q) && !findTrack(q.replace(/harmon(y|ies)/, ''))) {
      const g = T('Guitar');
      return { say: 'Spreading the harmonies further apart and nudging the guitar out of the lead’s way:', card: { title: 'Widen the harmonies', ops: [{ trackId: h1.id, param: 'pan', after: -0.5 }, { trackId: h2.id, param: 'pan', after: 0.5 }, { trackId: g.id, param: 'pan', after: 0.56 }] }, reads: [readTrack(h1), readTrack(h2), readTrack(g)].filter(Boolean) };
    }
    if (!real && /drum|kick|snare|punch|tight/.test(q) && !/mute|solo/.test(q) && !/\b(down|up|louder|quieter|lower|raise|boost|cut)\b|\d\s*db/.test(q)) {
      const d = T('Drums');
      return { say: 'For punch: a slower attack lets the transients through, a little more threshold holds the body, and a bit more saturation adds weight.', card: { title: 'Tighten the drums', ops: [devOp(d, 'ACE Compressor', 'Attack', 30), devOp(d, 'ACE Compressor', 'Threshold', -17), devOp(d, 'Saturator', 'Mix', 45)].filter(Boolean) }, reads: [readTrack(d)].filter(Boolean) };
    }
    if (/low end|mud|mask|bass.*kick|kick.*bass|sidechain/.test(q)) {
      if (HX.mcp.connected) {
        return { say: 'I have not measured low-end masking on this session yet. Run a scan in <b>Review</b> (⌘4) to check the low end.' };
      }
      const b = T('Bass');
      return { say: 'Kick and bass share energy around 72 Hz on the chorus downbeats. A 2 dB keyed dip on the bass clears it; the bass keeps its level between hits.', card: { title: 'Clean up the low end', ops: [devOp(b, 'hx Sidechain', 'Depth', 2), devOp(b, 'ACE EQ', 'Low', 0.5)].filter(Boolean) }, reads: [readTrack(b), readTrack(T('Drums'))].filter(Boolean) };
    }
    const t = findTrack(q);
    if (t && /unmute/.test(q)) return { say: 'Unmute <b>' + HX.esc(t.name) + '</b>?', card: { title: 'Unmute ' + t.name, ops: [{ trackId: t.id, param: 'mute', after: false }] } };
    if (t && /mute/.test(q)) return { say: 'Mute <b>' + HX.esc(t.name) + '</b>?', card: { title: 'Mute ' + t.name, ops: [{ trackId: t.id, param: 'mute', after: true }] } };
    if (t && /solo/.test(q)) return { say: 'Solo <b>' + HX.esc(t.name) + '</b>?', card: { title: 'Solo ' + t.name, ops: [{ trackId: t.id, param: 'solo', after: !t.solo }] } };
    const way = t ? louderOrQuieter(q) : 0;
    if (t && (way || /\bto\s+-?\d/.test(q))) {
      let db;
      if (/\bto\s+(-?\d+(\.\d+)?)/.test(q)) db = parseFloat(q.match(/\bto\s+(-?\d+(?:\.\d+)?)/)[1]);
      else { const amt = num ? Math.abs(parseFloat(num[1])) : 1.5; db = t.faderDb + (way < 0 ? -amt : amt); }
      db = HX.clamp(db, -60, 6);
      return { say: 'Setting <b>' + HX.esc(t.name) + '</b> from ' + HX.fmtDb(t.faderDb) + ' to ' + HX.fmtDb(db) + ' dB.', card: { title: t.name + ' volume', ops: [fader(t, db)] }, reads: [readTrack(t)].filter(Boolean) };
    }
    const late = real ? toolForWish(q) : null;
    if (late) return late;
    if (t && real) return { say: 'I am not sure what to do with <b>' + HX.esc(t.name) + '</b>. ' + WANTS_AI, chips: ['Connect an AI', 'Turn the ' + t.name.toLowerCase() + ' down 2 dB', 'Mute the ' + t.name.toLowerCase(), 'Solo the ' + t.name.toLowerCase()] };
    if (t) return { say: 'What would you like to do with <b>' + HX.esc(t.name) + '</b>?', chips: ['Turn the ' + t.name.toLowerCase() + ' down 2 dB', 'Mute the ' + t.name.toLowerCase(), 'Solo the ' + t.name.toLowerCase()] };
    if (real) return noAiYet();
    return { say: 'This is the scripted demo, so I only understand a few requests. In the real app this goes to the Assistant’s model, which sees the session through MCP. Try:', chips: ['Make the lead vocal sit forward', 'More space on the harmonies', 'Clean up the low end', 'Scan the mix'] };
  }

  /* ── registered studio tools callable by the Assistant & command palette ── */
  HX.assistantTools = HX.assistantTools || {};
  const arrangeLoopsTool = {
    name: 'arrange loops',
    description: 'Scan long takes for the best bar-aligned loops grouped by song part and send them to Session view in one undo step',
    run: async (opts) => {
      if (!HX.arranger || !HX.arranger.runAndSend) return { ok: false, error: 'Arranger not loaded' };
      return HX.arranger.runAndSend(opts || { switchView: true });
    },
  };
  HX.assistantTools['arrange loops'] = arrangeLoopsTool;
  HX.assistantTools.arrange_loops = arrangeLoopsTool;

  /* ── the real Assistant: the app's (chat.py), with the engine's tools; every change is an Approve / Cancel card ── */
  const R = {
    on: false, total: 0, rev: 0, run: '', items: [], pending: null, busy: false, label: '', why: '', ranDaw: false, ranTools: [],
    lastTurn: null, autonomy: 'ask_all', autonomyModes: [], userDeltasCount: 0, queue: [], queueHeld: false, jobs: [],
    es: null, esBroken: false,
  };
  let editQueueId = '', editQueueDraft = {}, editResendId = '', editResendDraft = {};
  function closeRealStream() {
    if (R.es) { try { R.es.close(); } catch (_) {} R.es = null; }
  }
  function openRealStream() {
    if (R.es || R.esBroken || !HX.api || !HX.api.inApp || typeof EventSource !== 'function') return;
    const tok = window.HX_TOKEN ? '&token=' + encodeURIComponent(window.HX_TOKEN) : '';
    try {
      const es = new EventSource('/api/chat/stream?since=' + (R.total || 0) + '&rev=' + (R.rev || 0) + tok);
      R.es = es;
      es.onmessage = (ev) => {
        try {
          const d = JSON.parse(ev.data);
          applyRealDelta(d);
          if (d && d.idle) { closeRealStream(); realPoll(false); }
        } catch (_) {}
      };
      es.onerror = () => {
        closeRealStream();
        R.esBroken = true;
        setTimeout(() => { R.esBroken = false; }, 5000);
      };
    } catch (_) { closeRealStream(); }
  }
  function mergeRealItems(st, full) {
    const addedIds = [], changedIds = [];
    if (full) { R.items = []; R.rev = 0; }
    const byId = Object.create(null);
    for (let i = 0; i < R.items.length; i++) if (R.items[i] && R.items[i].id) byId[R.items[i].id] = i;
    const incoming = (Array.isArray(st.changed) ? st.changed : []).concat(Array.isArray(st.items) ? st.items : []);
    for (let i = 0; i < incoming.length; i++) {
      const it = incoming[i];
      if (!it) continue;
      if (it.id && byId[it.id] != null) {
        if ((it.rev || 0) >= (R.items[byId[it.id]].rev || 0)) {
          R.items[byId[it.id]] = it;
          changedIds.push(it.id);
        }
      } else {
        if (it.id) byId[it.id] = R.items.length;
        R.items.push(it);
        if (it.id) addedIds.push(it.id);
      }
    }
    return { addedIds, changedIds };
  }
  function tryFastTokenPatch(addedIds, changedIds) {
    if (!body || tab !== 'chat' || !R.on || addedIds.length || !changedIds.length) return false;
    for (let i = 0; i < changedIds.length; i++) {
      const cid = changedIds[i];
      const it = R.items.find((x) => x && x.id === cid);
      const el = body.querySelector && body.querySelector('[data-item-id="' + cid + '"]');
      if (!it || !el) return false;
      if (it.kind === 'assistant' && !it.replaced) {
        const mdEl = el.querySelector('.hx-msg-md');
        if (!mdEl) return false;
        mdEl.innerHTML = md(it.text || '');
        const dot = el.querySelector('.hx-msg-live-dot');
        if (!it.live && dot) dot.remove();
        if (it.stopped && !el.querySelector('.hx-msg-stopped')) el.append(h('span.hx-msg-stopped', null, 'Stopped'));
      } else if (it.kind === 'thinking') {
        const tb = el.querySelector('.hx-think-body'), tl = el.querySelector('.hx-think-lbl');
        if (!tb || !tl) return false;
        tb.textContent = it.text || (it.done ? 'No reasoning summary.' : 'Working…');
        tl.textContent = !it.done ? 'Thinking…' : ('Thought for ' + Math.max(1, Math.round((Number(it.ms) || 0) / 1000)) + ' s');
        if (it.done) { const sp = el.querySelector('.hx-spinner'); if (sp) sp.remove(); }
      } else {
        return false;
      }
    }
    if (stick) body.scrollTop = endPlace();
    return true;
  }
  function applyRealDelta(d) {
    if (!d || typeof d !== 'object') return;
    if ((d.run && R.run && d.run !== R.run) || (typeof d.total === 'number' && d.total < R.total)) {
      R.total = 0; R.rev = 0;
      realPoll(true);
      return;
    }
    if (d.run) R.run = d.run;
    const { addedIds, changedIds } = mergeRealItems(d, false);
    if (typeof d.total === 'number') R.total = d.total;
    if (typeof d.rev === 'number') R.rev = Math.max(R.rev, d.rev);
    /* the stream says "finished" before the poll does. Only the poll knows what belongs to an end (Stop goes, the song is
       read again, the next queued message, Undo of the changes), and it knows an end by R.busy: so it is asked now */
    const ended = d.busy === false && R.busy && !R.sending;
    const was = JSON.stringify([R.busy, R.pending || null, R.queue, R.queueHeld, R.jobs]);
    if (d.busy) R.busy = true;
    if ('pending' in d) R.pending = d.pending;
    if (d.queue && Array.isArray(d.queue.items)) { R.queue = d.queue.items; R.queueHeld = !!d.queue.held; }
    if (Array.isArray(d.jobs)) R.jobs = d.jobs;
    if (HX.chat && typeof HX.chat.applyDelta === 'function') HX.chat.applyDelta(d, false);
    const moved = was !== JSON.stringify([R.busy, R.pending || null, R.queue, R.queueHeld, R.jobs]);
    if (addedIds.length || changedIds.length || moved) {
      if ((moved || !tryFastTokenPatch(addedIds, changedIds)) && tab === 'chat') renderBody();
    }
    if (ended) realPoll(false);
  }
  let lastReportedHistEntry = null;
  if (typeof HX.on === 'function') {
    HX.on('history', () => {
      const hist = S && Array.isArray(S.history) ? S.history : [];
      const top = hist.length ? hist[hist.length - 1] : null;
      if (!top || top === lastReportedHistEntry) return;
      lastReportedHistEntry = top;
      if (top.source === 'ai') return;
      if (R.lastTurn && R.lastTurn.count > 0 && !R.lastTurn.undone) R.lastTurn.user_edited_since = true;
      if (R.on && HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
        HX.api.post('/api/chat/user-delta', {
          summary: String(top.label || 'Manual session edit').slice(0, 220),
          category: 'session',
        }).catch(() => {});
      }
    });
  }
  HX.realAssistant = R;
  HX._assistant = {
    realCard, realAnswer, propose, audition, approve, cancel, cards, brain, commands,
    executeUiAction: executeAssistantUiAction,
    drainUiActions,
    localStudioHelp,
    localStudioCommand,
    quickAi,
    isAiUnconfigured,
    buildQuickAiCard,
    submitQuickGeminiKey,
    activateQuickCli,
    openQuickAiCard,
    realPoll,
  };      /* a seam for the tests (tests/test_daw_assistant.py runs this file with stand-ins) */
  function setTag() {
    if (!tagEl) return;
    tagEl.textContent = R.on ? 'LIVE' : 'DEMO';
    tagEl.dataset.info = R.on ? 'The app’s Assistant (' + R.label + '): ' + (HX.mcp.connected ? 'it reads the session through the engine and asks before every change. Same conversation as the Assistant tab.' : 'Studio UI actions & help ready (connect the engine for live track/mix control).')
      : 'Scripted demo replies' + (R.why ? ' (' + R.why + ')' : '') + '. The edits they propose are real ops.';
  }
  function readyProvider(st) {
    const s = st && st.settings, p = s && Array.isArray(s.providers) ? s.providers.find((x) => x && x.id === s.provider) : null;
    if (!p) return null;
    if (p.id === 'cli') {
      const clis = Array.isArray(st.clis) ? st.clis : (Array.isArray(s.clis) ? s.clis : []);
      return clis.some((c) => c && c.available && (!p.model || c.id === p.model)) ? p : null;
    }
    return (p.no_key || p.key_hint) && p.model ? p : null;
  }
  /* a card of the app itself (slices, a file to bring in, a sound to try): drawn the same with and without an AI */
  function appCard(it) {
    return HX.chatCards.render(it, {
      act: (action, value) => HX.api.post('/api/chat/card', { id: it.id, action, value, rev: it.rev }).then((res) => {
        if (res && res.card && HX.chat && HX.chat.cardFollowUp) HX.chat.cardFollowUp(res.card);
        if (HX.chat && HX.chat.cardRefused) HX.chat.cardRefused(res);
        realPoll(false);
        return res;                    /* the card goes on from its own answer (the slices card adds its track) */
      }),
    });
  }
  async function realPoll(full) {
    if (!HX.api.inApp) return;
    let st;
    const asked = full ? 0 : (R.total || 0);
    const askedRev = full ? 0 : (R.rev || 0);
    try { st = await HX.api.get('/api/chat/state?since=' + asked + '&rev=' + askedRev); } catch (e) { return; }
    if (!st || typeof st !== 'object') return;       // an empty or odd reply (the app restarting): try again next tick
    /* two polls can be on their way at once (the steady one, and the one right after a send or an answer). The one that
       asked from an older place would add the same messages a second time: it is dropped, the next tick reads on */
    if (!full && asked !== (R.total || 0)) return;
    if (!full && st.run && R.run && st.run !== R.run) { R.total = 0; R.rev = 0; return realPoll(true); }
    if (st.run) R.run = st.run;
    /* your message is still on its way to the app: a reply that left before it arrived says "not busy", which is not
       "finished" */
    const stBusy = !!st.busy || !!R.sending;
    const p = readyProvider(st), on = !!p;
    const prevUnconf = quickAi.unconfigured;
    quickAi.checked = true;
    if (st && st.settings && st.settings.provider) quickAi.prevProvider = st.settings.provider;
    const gemProv = st && st.settings && Array.isArray(st.settings.providers)
      ? st.settings.providers.find((x) => x && x.id === 'gemini') : null;
    quickAi.hadGeminiKey = !!(gemProv && gemProv.key_hint);
    quickAi.unconfigured = isAiUnconfigured(st);
    const rawClis = Array.isArray(st.clis) ? st.clis : (st.settings && Array.isArray(st.settings.clis) ? st.settings.clis : []);
    quickAi.clis = rawClis.filter((c) => c && c.available);
    if (!quickAi.unconfigured && !quickAi.forceOpen) quickAi.error = '';
    R.why = !p ? 'no model key: paste a free Google Gemini key above or pick an AI in Assistant ▾' : !HX.mcp.connected ? 'the engine is not connected' : '';
    if (Array.isArray(st.ui_actions)) {
      if (!uiActionsBootstrapped) {
        st.ui_actions.forEach((a) => { if (a && a.id) executedUiActionIds[String(a.id)] = true; });
      } else {
        const ranList = drainUiActions(st.ui_actions);
        const ackIds = ranList.filter((r) => r && r.id && !r.skipped).map((r) => r.id);
        if (ackIds.length && HX.api && typeof HX.api.post === 'function') {
          HX.api.post('/api/chat/ui-actions/ack', { ids: ackIds }).catch(() => {});
        }
      }
    }
    uiActionsBootstrapped = true;
    const items = Array.isArray(st.items) ? st.items : [];
    const changedItems = Array.isArray(st.changed) ? st.changed : [];
    if (!full && st.total < R.total) { R.total = 0; R.rev = 0; return realPoll(true); }   // a new conversation (another tab reset it)
    const { addedIds, changedIds } = mergeRealItems(st, full);
    if (!full && items.some((x) => x.kind === 'ask')) HX.emit('assistant', { what: 'card' });
    /* how a listen ended is said where it can be seen: the chat folds away once its question is answered */
    const ended = full ? null : items.filter((x) => x.kind === 'note' && /^(The Listener |Not sent: )/.test(String(x.text || ''))).pop();
    if (ended && HX.toast) setTimeout(() => { if (!chatShown()) HX.toast(String(ended.text).slice(0, 220), 6000); }, 400);
    if (full) {
      lastSpokenRealId = R.items.length;
    } else if (window.HXVoice && window.HXVoice.isSpeakEnabled() && items.length) {
      const fresh = items.filter((x) => (x.kind === 'assistant' && !x.live) || x.kind === 'ask');
      if (fresh.length) {
        const last = fresh[fresh.length - 1];
        const spoken = last.kind === 'ask'
          ? ((last.title || 'Proposed change') + '. ' + (last.summary || '') + ' Click Approve to apply.')
          : (last.text || '');
        if (spoken.trim()) window.HXVoice.speak(spoken);
      }
      lastSpokenRealId = R.items.length;
    }
    /* a card that was drawn earlier keeps its place: how it ended (approved and done, failed, cancelled) comes from the app */
    if (st.asks) R.items.forEach((x) => { const a = x.id && st.asks[x.id]; if (a) Object.assign(x, a); });
    const prevQueueSig = JSON.stringify(R.queue) + '|' + R.queueHeld;
    const prevJobsSig = JSON.stringify(R.jobs);
    if (st.queue && Array.isArray(st.queue.items)) { R.queue = st.queue.items; R.queueHeld = !!st.queue.held; }
    if (Array.isArray(st.jobs)) R.jobs = st.jobs;
    if (typeof st.rev === 'number') R.rev = Math.max(full ? 0 : R.rev, st.rev);
    if (HX.chat && typeof HX.chat.applyDelta === 'function') HX.chat.applyDelta(st, full);
    /* a card answered, or the turn finished: read every item again when server did not send rev deltas */
    if (!full && typeof st.rev !== 'number' && ((R.busy && !stBusy) || ((R.pending && R.pending.id) || null) !== ((st.pending && st.pending.id) || null))) return realPoll(true);
    const prevLastTurn = JSON.stringify(R.lastTurn || null);
    const prevAutonomy = R.autonomy;
    const nextLastTurn = st.last_turn || null;
    const nextAutonomy = (st.settings && st.settings.autonomy) || 'ask_all';
    const nextAutonomyModes = (st.settings && Array.isArray(st.settings.autonomy_modes)) ? st.settings.autonomy_modes : R.autonomyModes;
    const changed = full || items.length || changedItems.length || on !== R.on || prevUnconf !== quickAi.unconfigured
      || stBusy !== !!R.busy || JSON.stringify(st.pending) !== JSON.stringify(R.pending)
      || JSON.stringify(nextLastTurn) !== prevLastTurn || nextAutonomy !== prevAutonomy
      || (JSON.stringify(R.queue) + '|' + R.queueHeld) !== prevQueueSig || JSON.stringify(R.jobs) !== prevJobsSig;
    const finished = R.busy && !stBusy;
    const wasStopping = !!R.stopping;
    R.total = +st.total || 0; R.busy = stBusy; R.pending = st.pending; R.label = p ? p.label + ' · ' + p.model : '';
    R.lastTurn = nextLastTurn; R.autonomy = nextAutonomy; R.autonomyModes = nextAutonomyModes;
    R.userDeltasCount = +st.user_deltas_count || 0;
    if (!R.busy) R.stopping = false;
    if (R.busy || R.jobs.length) openRealStream(); else closeRealStream();
    if (awaitingReplyPopup && items.some((x) => x.kind === 'assistant' || x.kind === 'ask')) {
      awaitingReplyPopup = false;
      if (HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(true);
    } else if (workingPill) {
      const appEl = HX.$('#app');
      workingPill.hidden = !(appEl && appEl.classList.contains('as-solo-compact') && (awaitingReplyPopup || R.busy));
    }
    if (on !== R.on) { R.on = on; setTag(); if (on && !full) return realPoll(true); }
    /* regions, markers, names, undo...: anything past a mixer setting is read again in full */
    if (finished && R.ranDaw) {
      const ts = R.ranTools; R.ranDaw = false; R.ranTools = [];
      refreshFromEngine(ts.some((t) => !/^(track_set_|plugin_set_|region_)/.test(t || '')) ? 'all' : ts.some((t) => /^region_/.test(t || '')) ? 'regions' : '');
    }
    if (finished && !R.pending && R.queue.length && !st.queue) {
      let lastUserIdx = -1;
      for (let qi = R.items.length - 1; qi >= 0; qi--) {
        if (R.items[qi] && R.items[qi].kind === 'user') { lastUserIdx = qi; break; }
      }
      const turnItems = lastUserIdx >= 0 ? R.items.slice(lastUserIdx + 1) : R.items;
      const stoppedOrFailed = wasStopping || turnItems.some((x) => x && (
        x.kind === 'error'
        || (x.kind === 'ask' && x.what === 'budget' && x.answer !== 'ran')
        || (x.kind === 'note' && /^(stopped|stopped after\b)/i.test(String(x.text || '').trim()))
      ));
      if (stoppedOrFailed) {
        R.queue.length = 0;
      } else {
        const nextMsg = R.queue.shift();
        if (nextMsg && nextMsg.text) {
          setTimeout(() => HX.assistantAsk(nextMsg.text, { fromQueue: true }), 80);
        }
      }
    }
    if (changed && tab === 'chat') {
      if (!full && !tryFastTokenPatch(addedIds, changedIds)) renderBody();
      else if (full) renderBody();
    }
  }
  /* fast only while the Assistant works or waits for you; slow when idle (another tab may still write to it) */
  /* poll fast only while a reply or card is in flight; slower while the window is hidden (less CPU on older Macs) */
  (function loop() { setTimeout(() => realPoll(false).catch(() => {}).finally(loop), R.busy || R.pending ? 700 : ((typeof document !== 'undefined' && document.hidden) ? 6000 : 2500)); })();
  setTimeout(() => realPoll(true), 500);
  function md(t) {
    let x = HX.esc(t);
    x = x.replace(/```([\s\S]*?)```/g, (m, c) => '<code>' + c.replace(/^\w*\n/, '') + '</code>');
    x = x.replace(/`([^`\n]+)`/g, '<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>');
    return x.split('\n').map((l) => /^\s*#{1,6} /.test(l) ? '<b>' + l.replace(/^\s*#{1,6} /, '') + '</b>' : /^\s*[-*] /.test(l) ? '• ' + l.replace(/^\s*[-*] /, '') : l).join('<br>');
  }
  async function undoLastTurn() {
    if (!R.lastTurn || !R.lastTurn.count) return;
    if (R.lastTurn.user_edited_since) {
      HX.toast('Edited by hand since the last turn — use regular Undo (' + MOD + 'Z) so your edits are never undone.', 4200);
      return;
    }
    try {
      const res = await HX.api.post('/api/chat/undo-turn', {});
      if (res && res.ok) {
        HX.toast('Undid last turn (' + (res.undone_count || R.lastTurn.count) + ' change' + ((res.undone_count || R.lastTurn.count) === 1 ? '' : 's') + ')', 2600);
        if (res.last_turn) R.lastTurn = res.last_turn;
        refreshFromEngine('all');
        realPoll(true);
      } else {
        HX.toast((res && res.error) || 'Could not undo last turn', 3800);
      }
    } catch (e) {
      HX.toast((e && e.message) || 'Could not undo last turn', 3800);
    }
  }
  async function setAutonomyMode(mode) {
    try {
      const res = await HX.api.post('/api/chat/settings', { autonomy: mode });
      if (res && res.autonomy) R.autonomy = res.autonomy;
      const lbl = (R.autonomyModes.find((m) => m.id === R.autonomy) || {}).label || R.autonomy;
      HX.toast('Assistant permissions: ' + lbl, 2400);
      renderBody();
    } catch (e) {
      HX.toast('Could not save permission mode: ' + (e && e.message ? e.message : e), 3200);
    }
  }
  function buildAutonomyBar() {
    const modes = (R.autonomyModes && R.autonomyModes.length) ? R.autonomyModes : [
      { id: 'ask_all', label: 'Ask before every change' },
      { id: 'ask_destructive', label: 'Change freely, ask before deleting' },
      { id: 'never_ask', label: 'Never ask (DAW edits)' },
    ];
    const sel = h('select#asAutonomySelect', {
      'aria-label': 'Assistant autonomy mode',
      style: { fontSize: '11px', padding: '2px 6px', borderRadius: '6px', background: 'var(--bg2)', color: 'var(--tx1)', border: '1px solid var(--line)', maxWidth: '100%' },
      onchange: (e) => setAutonomyMode(e.target.value),
    }, modes.map((m) => h('option', { value: m.id, selected: m.id === R.autonomy ? 'selected' : null }, m.label)));
    const deltaNote = R.userDeltasCount > 0
      ? h('span', { style: { fontSize: '10px', color: 'var(--tx2)', whiteSpace: 'nowrap' } }, R.userDeltasCount + ' manual edit' + (R.userDeltasCount === 1 ? '' : 's') + ' noticed')
      : null;
    return h('div.as-autonomy-bar', {
      style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '6px', flexWrap: 'wrap', padding: '4px 6px', marginBottom: '6px', borderRadius: '8px', background: 'var(--bg2)', border: '1px solid var(--line)' },
    }, h('span', { style: { fontSize: '11px', color: 'var(--tx2)', fontWeight: '600' } }, 'Control'), sel, deltaNote);
  }
  function buildTurnLedger() {
    const lt = R.lastTurn;
    if (!lt || !lt.count || lt.undone) return null;
    const refused = !!lt.user_edited_since;
    const btn = h('button.btn.sm' + (refused ? '' : '.ghost'), {
      type: 'button',
      id: 'btnUndoLastTurn',
      disabled: refused,
      title: refused ? 'You edited the session by hand since the last turn; use ' + MOD + 'Z instead' : 'Undo every change from the last reply in one step',
      onclick: undoLastTurn,
    }, refused ? 'Edited since (use ' + MOD + 'Z)' : '↶ Undo this turn');
    const list = h('details', { style: { marginTop: '4px', fontSize: '11px', color: 'var(--tx2)' } },
      h('summary', { style: { cursor: 'pointer' } }, 'What changed (' + lt.count + ')'),
      h('ul', { style: { margin: '4px 0 0 14px', padding: '0' } },
        (lt.changes || []).map((c) => h('li', null, (c.title || c.tool) + (c.summary ? ' — ' + c.summary : '')))));
    return h('div.as-turn-ledger', {
      style: { padding: '6px 8px', margin: '6px 0', borderRadius: '8px', background: 'var(--bg2)', border: '1px solid var(--line)' },
    },
      h('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', flexWrap: 'wrap' } },
        h('span', { style: { fontSize: '11px', fontWeight: '600', color: 'var(--tx1)' } }, 'Last turn · ' + lt.count + ' change' + (lt.count === 1 ? '' : 's')),
        btn),
      list,
      HX.tasteRating ? HX.tasteRating({ what: 'fix', id: lt.turn_id, about: lt.changes.map((c) => c.title || c.tool).join('; ').slice(0, 150) }) : null);
  }
  function copyPlain(txt) {
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(String(txt || '')).catch(() => {});
    }
  }
  function realToolRow(it) {
    const state = it.state || 'ok';
    const msStr = (it.ms != null && state !== 'run') ? (HX.chat && HX.chat.fmtMs ? HX.chat.fmtMs(it.ms) : (it.ms + ' ms')) : '';
    const ico = state === 'run'
      ? h('span.hx-tool-ico', { 'aria-label': 'Running' }, h('span.hx-spinner', { 'aria-hidden': 'true' }))
      : h('span.hx-tool-ico', { 'aria-hidden': 'true' }, state === 'ok' ? '✓' : state === 'fail' ? '✗' : '■');
    const det = String(it.detail || '').trim();
    const detEl = det ? h('div.hx-tool-det', { hidden: true }, det) : null;
    const detBtn = det ? h('button.hx-tool-det-btn', {
      type: 'button', 'aria-expanded': 'false',
      onclick: () => { detEl.hidden = !detEl.hidden; detBtn.textContent = detEl.hidden ? 'Details ▸' : 'Details ▾'; detBtn.setAttribute('aria-expanded', String(!detEl.hidden)); },
    }, 'Details ▸') : null;
    return h('div.hx-tool.st-' + state, { 'data-item-id': it.id || '' },
      h('div.hx-tool-row', null, ico, h('span.hx-tool-lbl', null, it.label || it.text || it.name || 'Tool'), msStr ? h('span.hx-tool-ms', null, msStr) : null, detBtn),
      detEl);
  }
  let queueChain = Promise.resolve();
  function enqueueQueueCall(fn) {
    const next = queueChain.then(fn, fn);
    queueChain = next.catch(() => {});
    return next;
  }
  function realQueueOp(op, id, text) {
    return enqueueQueueCall(() => HX.api.post('/api/chat/queue', { op, id, text, view: S.ui && S.ui.view }))
      .then((res) => { if (op === 'send_now' || op === 'resend') { R.esBroken = false; openRealStream(); } realPoll(false); return res; })
      .catch((e) => { HX.toast && HX.toast((e && e.message) || 'Queue action failed', 3000); });
  }
  function renderReal() {
    if (shouldShowQuickAiCard()) body.append(buildQuickAiCard());
    if (quickAi.connectedMsg) body.append(buildQuickAiSuccessBanner());
    body.append(buildAutonomyBar());
    if (!R.items.length) body.append(msgEl({ role: 'ai', html: '<b>' + HX.esc(R.label || 'Assistant') + '</b> · <span class="as-promise">AI molds around your human feel — your takes are never overwritten.</span> Ask anything about HypnoDAW, or tell me what to do: make a part, fix a take, mix or master.', chips: starterChips(), intro: true, real: true }));

    const rows = (HX.chat && typeof HX.chat.buildDisplayRows === 'function')
      ? HX.chat.buildDisplayRows(R.items)
      : R.items.filter((x) => x && !x.gone).map((it, idx) => ({ rowId: it.id || ('r' + idx), kind: it.kind, item: it }));
    const showTh = !!(HX.chat && HX.chat.getShowThinking && HX.chat.getShowThinking());
    let lastUid = '';
    for (let i = R.items.length - 1; i >= 0; i--) {
      if (R.items[i] && R.items[i].kind === 'user' && !R.items[i].replaced && !R.items[i].gone) { lastUid = R.items[i].id || ''; break; }
    }
    const maxVisible = rows.length > 120 ? 100 : rows.length;
    const startIdx = Math.max(0, rows.length - maxVisible);
    if (startIdx > 0) {
      body.append(h('div.msg.sys', null, 'Showing latest ' + maxVisible + ' of ' + rows.length + ' items'));
    }
    for (let i = startIdx; i < rows.length; i++) {
      const row = rows[i];
      if (row.kind === 'tool-group') {
        const totalMs = row.items.reduce((a, x) => a + (Number(x.ms) || 0), 0);
        const det = h('details.hx-tool-group', null,
          h('summary', null, h('span.hx-tool-ico', { 'aria-hidden': 'true' }, '✓'), h('span.hx-tool-lbl', null, 'Read ' + row.items.length + ' things'), totalMs > 0 ? h('span.hx-tool-ms', null, HX.chat.fmtMs(totalMs)) : null));
        const list = h('div.hx-tool-group-list');
        row.items.forEach((t) => list.append(realToolRow(t)));
        det.append(list);
        body.append(det);
        continue;
      }
      const it = row.item;
      if (it.kind === 'user') {
        const uEl = h('div.msg.me' + (it.replaced ? '.replaced' : ''), { 'data-item-id': it.id || '' }, it.text);
        if (it.id && it.id === lastUid && !R.busy && !it.replaced) {
          uEl.append(h('div.hx-msg-actions', null,
            h('button.hx-mini-btn', {
              type: 'button', 'aria-label': 'Edit and resend your last message',
              hidden: editResendId === it.id,
              onclick: () => { editResendId = it.id; editResendDraft = { text: it.text || '' }; stick = false; renderBody(); },
            }, 'Edit & resend')));
          if (editResendId === it.id) {
            const shut = () => { editResendId = ''; renderBody(); };
            const go = () => { const v = String(editResendDraft.text || '').trim(); if (!v) return; editResendId = ''; stick = true; realQueueOp('resend', '', v); };
            uEl.append(h('div.hx-resend-box', null,
              HX.chat.editField(h('textarea', { 'aria-label': 'Edit your message' }), editResendDraft, go, shut),
              h('div.hx-msg-actions', null,
                h('button.btn.sm.hx-card-btn.pri', { type: 'button', onclick: go }, 'Resend'),
                h('button.btn.sm.hx-card-btn.quiet', { type: 'button', onclick: shut }, 'Cancel'))));
          }
        }
        body.append(uEl);
      } else if (it.kind === 'assistant') {
        const aiEl = h('div.msg.ai' + (it.replaced ? '.replaced' : ''), { 'data-item-id': it.id || '' },
          h('div.hx-msg-md', { html: md(it.text || '') }));
        if (it.live) aiEl.append(h('span.hx-msg-live-dot', { 'aria-label': 'Writing' }));
        if (it.stopped) aiEl.append(h('span.hx-msg-stopped', null, 'Stopped'));
        if (!it.live && (it.text || '').trim()) {
          const cp = h('button.hx-mini-btn', { type: 'button', 'aria-label': 'Copy reply', onclick: () => { copyPlain(it.text); cp.textContent = 'Copied'; setTimeout(() => { cp.textContent = 'Copy'; }, 1400); } }, 'Copy');
          aiEl.append(h('div.hx-msg-actions', null, cp));
        }
        body.append(aiEl);
      } else if (it.kind === 'thinking') {
        const bodyTh = h('div.hx-think-body', { hidden: !showTh }, it.text || (it.done ? 'No reasoning summary.' : 'Working…'));
        const caret = h('span.hx-think-caret', { 'aria-hidden': 'true' }, showTh ? '▾' : '▸');
        const lbl = !it.done ? 'Thinking…' : ('Thought for ' + Math.max(1, Math.round((Number(it.ms) || 0) / 1000)) + ' s');
        const headBtn = h('button.hx-think-head', {
          type: 'button', 'aria-expanded': String(showTh),
          onclick: () => {
            const nxt = bodyTh.hidden;
            bodyTh.hidden = !nxt;
            caret.textContent = nxt ? '▾' : '▸';
            headBtn.setAttribute('aria-expanded', String(nxt));
            if (HX.chat && HX.chat.setShowThinking) HX.chat.setShowThinking(nxt);
          },
        }, caret, !it.done ? h('span.hx-spinner', { 'aria-hidden': 'true' }) : null, h('span.hx-think-lbl', null, lbl));
        body.append(h('div.hx-think', { 'data-item-id': it.id || '' }, headBtn, bodyTh));
      } else if (it.kind !== 'card' || HX.chatCards) {
        body.append(appItem(it));
      } else {
        body.append(h('div.msg.sys', null, it.text));
      }
    }
    const ledger = buildTurnLedger();
    if (ledger) body.append(ledger);
    if (Array.isArray(R.jobs) && R.jobs.length) {
      const jr = h('div.hx-job-chips', { role: 'status', 'aria-label': 'Running background tasks' });
      R.jobs.forEach((j) => {
        const pct = j.pct == null ? '' : (' ' + Math.round(j.pct) + '%');
        jr.append(h('div.hx-job-chip', null,
          j.state === 'run' ? h('span.hx-spinner', { 'aria-hidden': 'true' }) : null,
          h('span', null, j.label + pct + (j.state === 'paused' ? ' (paused)' : '')),
          j.pausable ? h('button.hx-mini-btn', { type: 'button', onclick: () => HX.api.post('/api/chat/job', { id: j.id, action: j.state === 'paused' ? 'resume' : 'pause' }).then(() => realPoll(false)) }, j.state === 'paused' ? 'Go on' : 'Pause') : null,
          h('button.hx-mini-btn', { type: 'button', onclick: () => HX.api.post('/api/chat/job', { id: j.id, action: 'cancel' }).then(() => realPoll(false)) }, 'Cancel')));
      });
      body.append(jr);
    }
    if (R.queue.length) {
      if (R.queueHeld) {
        body.append(h('div.hx-queue-held', null,
          h('span', null, 'Stopped, so these wait: they go out after your next message.'),
          h('button.hx-mini-btn', { type: 'button', onclick: () => realQueueOp('clear') }, 'Clear queue')));
      }
      R.queue.forEach((qm, idx) => {
        if (qm.id && editQueueId === qm.id) {
          const inp = h('input.hx-choice-other-in', { type: 'text', value: qm.text, 'aria-label': 'Edit queued message' });
          const save = h('button.hx-mini-btn', { type: 'button', onclick: () => { const v = (inp.value || '').trim(); editQueueId = ''; if (v) realQueueOp('edit', qm.id, v); else renderBody(); } }, 'Save');
          HX.chat.editField(inp, editQueueDraft, () => save.click(), () => { editQueueId = ''; renderBody(); });
          body.append(h('div.hx-queue-item', null, h('span.hx-queue-tag', null, 'Edit'), inp, save));
          return;
        }
        body.append(h('div.hx-queue-item.as-queued', null,
          h('span.hx-queue-tag', null, 'Queued'),
          h('span.hx-queue-text', { title: qm.text }, qm.text),
          qm.id ? h('button.hx-mini-btn', { type: 'button', title: 'Stop current reply and send this now', onclick: () => realQueueOp('send_now', qm.id) }, 'Send now') : null,
          qm.id ? h('button.hx-mini-btn', { type: 'button', onclick: () => { editQueueId = qm.id; editQueueDraft = { text: qm.text }; renderBody(); } }, 'Edit') : null,
          h('button.hx-mini-btn', {
            type: 'button', 'aria-label': 'Remove queued message',
            onclick: () => {
              if (qm.id) realQueueOp('remove', qm.id).then((r) => { if (input && !input.value) input.value = (r && r.text) || qm.text || ''; });
              else { R.queue.splice(idx, 1); renderBody(); }
            },
          }, '×')));
      });
    }
    if (R.items.length && !R.busy && !R.pending) {
      const viewNow = (S.ui && S.ui.view) || 'arrange';
      const sug = viewChips(viewNow);
      if (sug.length) {
        body.append(h('div.chips.as-quick-prompts', { role: 'group', 'aria-label': 'Suggestions for ' + viewNow, style: { marginTop: '6px' } },
          sug.map((c) => h('button.chip-btn', {
            type: 'button', title: c.why || c.label, 'data-suggest-id': c.id,
            onclick: () => { if (typeof c.run === 'function') c.run(HX.chatSuggest.buildContext({ view: viewNow })); else HX.assistantAsk(c.run); },
          }, c.label))));
      }
      placeNextSteps(body);
    }
    if (R.busy && !R.pending) {
      const working = h('div.msg.ai', { html: '<span class="typing"><i></i><i></i><i></i></span>' });
      working.append(h('button.btn.sm.as-stop', { type: 'button', disabled: !!R.stopping, style: { marginLeft: '10px', verticalAlign: 'middle' },
        'aria-label': 'Stop the Assistant', 'data-info': 'Stop this reply. What it has already said stays, and nothing more is changed',
        onclick: stopReply }, R.stopping ? 'Stopping…' : '■ Stop'));
      body.append(working);
    }
  }
  /* Stop: the app gives up the reply in progress (POST /api/chat/stop). One click is one request; if it does not take,
     the button comes back so it can be pressed again */
  async function stopReply() {
    if (R.stopping || !R.busy) return;
    R.stopping = true;
    R.queue.length = 0;
    renderBody();
    try { await HX.api.post('/api/chat/stop', {}); }
    catch (e) { R.stopping = false; HX.toast('Could not stop the Assistant: ' + (e && e.message ? e.message : e), 3600); renderBody(); return; }
    awaitingReplyPopup = false; R.sending = false;
    if (workingPill) workingPill.hidden = true;
    HX.toast('Stopping the Assistant…', 1800);
    setTimeout(() => { if (R.stopping) { R.stopping = false; if (tab === 'chat') renderBody(); } }, 8000);
    realPoll(false);
  }
  /* One card of the real Assistant: what it will do in plain words, what it changes (before → after), the exact call under a
     disclosure, what undo can do for it, and the real outcome once answered (approved and done, failed, cancelled...). */
  function realCard(it) {
    const live = R.pending && R.pending.id === it.id, daw = it.what === 'daw', hear = it.what === 'listen', scan = it.what === 'scan', budget = it.what === 'budget', measure = it.what === 'measure';
    const cls = live ? '' : it.answer === 'ran' ? '.done' : (it.answer === 'failed' || it.answer === 'partial') ? '.failed' : '.cancelled';
    const el = h('div.card' + cls);
    it._seen = it._seen || Date.now();
    const title = daw ? (it.title || it.tool) : scan ? (it.title || 'Save the session and scan it') : budget ? (it.title || 'This message has used a lot: keep going?') : measure ? (it.title || 'Measure the mix') : hear ? (it.title || 'Listen to the song') : 'Run a HypnoMix command';
    const words = hear && HX.chat && HX.chat.askWords ? HX.chat.askWords(it) : null;
    el.append(h('div.card-h', null, h('b', null, title), h('small', null, daw ? (isSimpleLayoutActive() ? 'change' : 'engine call') : budget ? 'tokens' : scan ? 'scan' : measure ? 'measure' : hear ? 'Listener' : 'HypnoDAW')));
    if ((daw || scan || budget || measure || words) && it.summary) el.append(h('p.card-says', null, it.summary));
    /* what it changes, read from the engine just before the card was shown: before → after */
    if ((it.rows || []).length) el.append(h('table.rows', null, it.rows.map((r) => {
      const i = String(r.what).lastIndexOf(' · '), tk = i > 0 ? r.what.slice(0, i) : r.what, pm = i > 0 ? r.what.slice(i + 3) : '';
      return h('tr', null, h('td.tk', null, tk), h('td.pm', null, pm), h('td.v', null, String(r.before)), h('td.arrow', null, '→'), h('td.v.after', null, String(r.after)));
    })));
    if (daw) el.append(h('details', null, h('summary', null, isSimpleLayoutActive() ? 'Technical details' : 'The exact call to the engine'), h('pre', null, it.tool + ' ' + JSON.stringify(it.arguments || {}, null, 1))));
    else if (words && it.summary) el.append(h('details', null, h('summary', null, words.allName), h('pre', null, it.text)));
    else if (!budget && !measure) el.append(h('pre', null, it.text));
    const foot = h('div.card-f');
    if (live) {
      const note = daw ? 'Nothing changes until you approve. ' + (it.undo_text || 'check the card before you approve')
        : hear ? (words ? words.note : 'a reduced mono copy of this song only') : scan ? 'saves the session; the scan itself changes nothing' : measure ? 'the file is temporary; any tried setting is put back' : budget ? 'Keep going gives it another token allowance' : 'writes a new file, never over yours';
      foot.append(h('span.note', null, note));
      /* Approve is a plain button: Enter approves only while it has focus (and not as a held key, nor in the first moments
         after the card appears); there is no key that approves a card you have not looked at */
      /* more than one way to say yes (all of a long song, or its first minutes): one button for each, and the answer names it */
      const ways = it.options && it.options.length ? it.options : [{ label: daw || scan || measure ? 'Approve' : budget ? 'Keep going' : words ? words.yes[0].label : hear ? 'Send it' : 'Run it' }];
      foot.append(...ways.map((w) => h('button.btn.ai', { 'data-approve': '1', onkeydown: noRepeat, onclick: (e) => { if (tooSoon(e, it._seen)) return; realAnswer(it, true, w.value); } }, w.label)),
        h('button.btn', { onclick: () => realAnswer(it, false) }, (daw || scan || measure ? 'Cancel' : budget ? 'Stop here' : 'Don’t') + ' ', h('kbd', null, 'Esc')));
    } else {
      const said = words ? words.said : it.answer === 'sending' ? (isSimpleLayoutActive() ? 'Approved · one moment…' : 'Approved · sending it to the engine…')
        : it.answer === 'ran' ? (daw ? (isSimpleLayoutActive() ? 'Approved · done' : 'Approved · applied in the engine') + (it.now ? (isSimpleLayoutActive() ? ' · now: ' : ' · reads back: ') + it.now : '') : budget ? 'You said keep going' : scan ? 'Approved · saved and scanned' : measure ? 'Measured · ' + (it.now || '') : 'Done')
        : it.answer === 'partial' ? 'Approved, but only some steps worked: ' + (it.error || 'a step failed') + ' · the steps that worked stay (Undo this turn takes them back)'
        : it.answer === 'failed' ? 'Approved, but the engine said: ' + (it.error || 'it failed') + (/may (or may not|remain)/.test(it.error || '') ? '' : ' · nothing changed')
        : it.answer === 'declined' ? (budget ? 'Stopped' : 'Cancelled · nothing changed')
        : it.answer === 'expired' ? 'Expired unanswered · nothing changed' : 'Not waiting any more';
      foot.append(h('span.state', null, said));
    }
    el.append(foot);
    return el;
  }
  async function realAnswer(it, ok, choice) {
    if (it._sent) return;                                   /* one click, one answer */
    it._sent = true;
    try { await HX.api.post('/api/chat/answer', { id: it.id, ok: ok === true, choice: ok === true ? choice : undefined, digest: it.digest || (R.pending && R.pending.id === it.id ? R.pending.digest : undefined) }); }
    catch (e) { it._sent = false; HX.toast(e.message, 3000); return; }
    it.answer = ok ? (it.what === 'daw' ? 'sending' : 'ran') : 'declined';
    /* a measurement tries settings and puts them back: read the mix again too, or the page can keep showing a tried value */
    if (ok && (it.what === 'daw' || it.what === 'measure')) { R.ranDaw = true; R.ranTools.push(it.what === 'daw' ? it.tool : 'track_set_ (tried, then put back)'); }
    R.pending = null; renderBody(); realPoll(false);
    HX.emit('assistant', { what: 'answered', how: ok ? 'approved' : 'cancelled' });
  }
  /* The whole song read again. New tracks, and effects added at the end of a chain, change nothing the undo list points at,
     so what was done before can still be undone. When a track or an effect is gone or has moved, the list starts again. */
  async function readAll() {
    let onlyNew = typeof HX.reloadKeepingHistory === 'function';
    if (onlyNew) {
      const there = new Set((((await HX.mcp.tracksList()) || {}).tracks || []).map((r) => String(r.id)));
      for (const t of HX.allTracks().filter((x) => x.real)) {
        if (!there.has(String(t.id))) { onlyNew = false; break; }
        const was = t.devices.filter((d) => d.real).map((d) => d.index + d.name).join('|');
        const is = (((await HX.mcp.trackInfo(t.id)) || {}).plugins || []).map((p) => p.index + (p.displayName || p.name)).join('|');
        if (was && is !== was && !is.startsWith(was + '|')) { onlyNew = false; break; }
      }
    }
    await (onlyNew ? HX.reloadKeepingHistory() : HX.loadFromEngine());
  }
  /* after approved engine calls: read the mix again, so faders, mutes, sends and plug-ins show what the engine has */
  async function refreshFromEngine(full) {
    if (!HX.mcp.connected) return;
    try {
      if (full === 'all') { await readAll(); return; }
      const tl = await HX.mcp.tracksList(), routes = (tl && tl.tracks) || [];
      const real = HX.allTracks().filter((t) => t.real);
      if (routes.length !== real.length || routes.some((r) => !HX.track(r.id))) { await readAll(); return; }
      for (const t of real) {
        const ti = await HX.mcp.trackInfo(t.id);
        /* a plug-in added, removed or moved: read the whole session again (the device chain is built there) */
        const was = t.devices.filter((d) => d.real).map((d) => d.index + d.name).join('|');
        if ((ti.plugins || []).map((p) => p.index + (p.displayName || p.name)).join('|') !== was) { await readAll(); return; }
        if (ti.fader) t.faderDb = ti.fader.db;
        if (ti.pan) t.pan = 1 - 2 * ti.pan.position;
        t.mute = !!ti.mute; t.solo = !!ti.solo; t.arm = !!ti.recEnabled;
        (ti.sends || []).forEach((sd) => { const x = t.sends.find((y) => y.index === sd.index); if (x) x.db = sd.db; });
        (ti.plugins || []).forEach((pl) => { const d = t.devices.find((y) => y.index === pl.index); if (d) d.on = !!pl.enabled; });
        /* a region moved, resized, muted: place it again; one added or gone (split, copy, remove): read it all */
        if (full === 'regions' && t.kind !== 'bus' && !t.isMaster && HX.refreshRegions) continue; // all at once below
        if (full === 'regions' && t.kind !== 'bus' && !t.isMaster) {
          const rg = (((await HX.mcp.trackRegions(t.id)) || {}).regions || [])
            .filter((g) => g && !(HX.timeOps && HX.timeOps.isHoldingRegion && HX.timeOps.isHoldingRegion(g)));
          if (rg.length !== t.clips.length || rg.some((g) => !t.clips.find((c) => String(c.id) === String(g.regionId)))) { await HX.loadFromEngine(); return; }
          const sr = HX.S.session.sampleRate || 48000, bpm = HX.S.session.tempo || 120, s2b = (n) => (n / sr) * (bpm / 60);
          rg.forEach((g) => { const c = t.clips.find((x) => String(x.id) === String(g.regionId)); c.start = s2b(g.startSample); c.len = Math.max(0.25, s2b(g.lengthSamples)); c.muted = g.muted; c.name = g.name; });
        }
      }
      /* regions through the Arrangement's own re-read (js/regions.js): splits, removes, gains, fades and peaks,
         keeping the view's undo history */
      if (full === 'regions' && HX.refreshRegions) await HX.refreshRegions(real.filter((t) => t.kind !== 'bus' && !t.isMaster).map((t) => t.id));
      HX.emit('session-light'); HX.emit('select'); HX.emit('devices');
    } catch (e) { HX.log('err', 'reading the mix again · ' + e.message); }
  }
  HX.refreshFromEngine = refreshFromEngine;

  /* an AI provider is set up: a request in free words can be sent to it */
  HX.assistantHasAi = () => !!R.on;

  HX.assistantAsk = function (text, opts) {
    if (!text.trim()) return;
    const typed = !!(opts && opts.typed);                    // from the Assistant's own box: put back there if it cannot be sent
    HX.emit('assistant', { what: 'asked' });                 // the guided tours listen for these (what: asked, card, hear, answered)
    if (R.on) {
      const spoken = !!(opts && opts.spoken);
      uiActionsBootstrapped = true;
      if (HX.$('#app').classList.contains('dock-min')) HX.toggleDock();
      setTab('chat');
      const clean = text.trim();
      const view = S.ui && S.ui.view;
      if (R.busy) {
        toLatest = true;
        enqueueQueueCall(() => HX.api.post('/api/chat/queue', { op: 'add', text: clean, view, spoken }))
          .then((res) => {
            if (res && res.queue && Array.isArray(res.queue.items)) R.queue = res.queue.items;
            if (res && !res.queued) { R.busy = true; openRealStream(); }
            renderBody();
            realPoll(false);
          })
          .catch(() => { R.queue.push({ text: clean, view }); renderBody(); });
        HX.toast('Queued — will send after this step (edit, Send now, or ↑ to recall)', 2400);
        return true;
      }
      awaitingReplyPopup = true;
      R.busy = true; R.sending = true; R.stopping = false; R.esBroken = false;
      if (workingPill && HX.$('#app') && HX.$('#app').classList.contains('as-solo-compact')) workingPill.hidden = false;
      toLatest = true;                                       // your own message is always in view
      renderBody();
      enqueueQueueCall(() => HX.api.post('/api/chat/queue', { op: 'add', text: clean, view, spoken })).then((res) => {
        R.sending = false;
        if (res && res.queue && Array.isArray(res.queue.items)) R.queue = res.queue.items;
        openRealStream();
        return realPoll(false);
      }).catch((e) => {
        R.sending = false; awaitingReplyPopup = false; R.busy = false; if (workingPill) workingPill.hidden = true;
        if (typed && input && !input.value) input.value = text;   /* not sent: the words are back in the box, not lost */
        HX.toast((e && e.message ? e.message : 'The message could not be sent') + (typed ? ' · your message is back in the box' : ''), 3600); renderBody();
      });
      return true;
    }
    if (HX.$('#app').classList.contains('dock-min')) HX.toggleDock();
    setTab('chat');
    awaitingReplyPopup = true;
    if (workingPill && HX.$('#app') && HX.$('#app').classList.contains('as-solo-compact')) workingPill.hidden = false;
    me(text);
    if (HX.mcp.connected && HX.api && HX.api.inApp) HX.api.post('/api/chat/memory', { action: 'said', text }).catch(() => {});      /* Taste Memory hears it here too, AI or not */
    const typing = { role: 'ai', html: '', typing: true };
    toLatest = true;
    msgs.push(typing); renderBody();
    setTimeout(() => {
      const ti = msgs.indexOf(typing); if (ti >= 0) msgs.splice(ti, 1);   /* gone already (the session was read again): never the newest message instead */
      let r;
      try { r = brain(text); } catch (e) { r = HX.mcp.connected ? noAiYet() : { say: 'That scripted reply was written for the mock session’s tracks (Lead Vocal, Harmony 1/2, …), which this session does not have. Track-named requests work anywhere: try “turn the ' + HX.esc((S.session.tracks[0] || S.session.master).name.toLowerCase()) + ' down 2 dB”.' }; }
      readFirst(r.reads).catch(() => {}).then(() => {       /* a read that failed still gets its answer (the working mark never stays up) */
        ai(r.say, r.chips, r.reads);
        const shown = r.card ? propose(r.card) : false;
        if (r.card && !shown) ai('Already there: nothing to change.');
        if (window.HXVoice && window.HXVoice.isSpeakEnabled()) {
          const spoken = (r.say || '') + (shown && r.card && r.card.title ? (' Proposed: ' + r.card.title + '. Click Approve to apply.') : '');
          if (spoken.trim()) window.HXVoice.speak(spoken);
        }
        awaitingReplyPopup = false;
        if (HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(true);
        renderBody();
        if (r.after && !r.card) setTimeout(() => { ai(r.after); renderBody(); }, 400);
        else if (r.after && shown) r.card.after = r.after;
      });
    }, 420 + Math.random() * 380);
  };
  /* The reads a reply is based on. Connected, they are real MCP calls made before the reply;
     on the mock they are logged. Either way they are listed above the reply. */
  async function readFirst(reads) {
    for (const r of reads || []) {
      if (HX.mcp.connected) { try { await HX.mcp.call(r.tool, r.args || {}); } catch (e) { r.label = (r.label || r.tool) + '  (failed)'; } }
      else HX.log('mock', r.tool + ' ' + JSON.stringify(r.args || {}));
    }
  }
  const readTrack = (t) => t && { tool: 'track_get_info', args: { id: t.id }, label: 'track_get_info ' + t.name };

  /* ── palette ── */
  function commands() {
    const c = [
      { k: 'Transport', n: 'Play / Stop', kb: 'Space', run: HX.toggle },
      { k: 'Transport', n: 'Go to start', kb: 'Home', run: () => (HX.goToStart ? HX.goToStart() : HX.locate(0)) },
      { k: 'Transport', n: 'Toggle loop', kb: 'L', run: HX.toggleLoop },
      { k: 'Transport', n: 'Toggle metronome', kb: 'K', run: () => HX.toggleMetro() },
      { k: 'Assistant', n: 'Voice Mode (Talk to Assistant)', kb: IS_MAC ? '⌥⇧V' : 'Alt+Shift+V', run: () => HX.toggleAssistantVoice && HX.toggleAssistantVoice() },
      { k: 'Assistant', n: 'Toggle Read Replies Aloud', kb: '', run: () => HX.toggleAssistantSpeak && HX.toggleAssistantSpeak() },
      { k: 'Assistant', n: 'Connect Free Google AI', kb: '', run: () => openQuickAiCard() },
      { k: 'Layout', n: 'Switch to Simple Mode', kb: '', run: () => executeAssistantUiAction({ action: 'set_layout_mode', params: { mode: 'simple' }, summary: 'Switched to Simple Mode' }) },
      { k: 'Layout', n: 'Switch to Advanced Mode', kb: '', run: () => executeAssistantUiAction({ action: 'set_layout_mode', params: { mode: 'advanced' }, summary: 'Switched to Advanced Mode' }) },
      { k: 'Layout', n: 'DAW Emulator: HypnoDAW Native', kb: '⇧⌘E', run: () => executeAssistantUiAction({ action: 'set_emulator', params: { emulator: 'default' }, summary: 'Switched to HypnoDAW Native layout' }) },
      { k: 'Layout', n: 'DAW Emulator: GB-style', kb: '⇧⌘E', run: () => executeAssistantUiAction({ action: 'set_emulator', params: { emulator: 'gb' }, summary: 'Switched to GB-style layout' }) },
      { k: 'Layout', n: 'DAW Emulator: Logic-style', kb: '⇧⌘E', run: () => executeAssistantUiAction({ action: 'set_emulator', params: { emulator: 'logic' }, summary: 'Switched to Logic-style layout' }) },
      { k: 'Layout', n: 'DAW Emulator: PT-style', kb: '⇧⌘E', run: () => executeAssistantUiAction({ action: 'set_emulator', params: { emulator: 'pt' }, summary: 'Switched to PT-style layout' }) },
      { k: 'Layout', n: 'DAW Emulator: Ableton Live', kb: '⇧⌘E', run: () => executeAssistantUiAction({ action: 'set_emulator', params: { emulator: 'ableton' }, summary: 'Switched to Ableton Live layout' }) },
      { k: 'File', n: 'New Project', kb: '⌘N', run: () => { if (typeof HX.startQuickNewProject === 'function') HX.startQuickNewProject(); else if (typeof HX.openNewSetDialog === 'function') HX.openNewSetDialog(); } },
      { k: 'File', n: 'Open Existing Session / Scan Local Projects', kb: '⌘O', run: () => executeAssistantUiAction({ action: 'open_dialog', params: { dialog: 'open_session' }, summary: 'Opened Open Existing Session' }) },
      { k: 'File', n: 'Export Audio / Stems', kb: '⇧⌘R', run: () => executeAssistantUiAction({ action: 'open_dialog', params: { dialog: 'export' }, summary: 'Opened Export Audio / Stems' }) },
      { k: 'File', n: 'New from Template', kb: '', run: () => executeAssistantUiAction({ action: 'open_dialog', params: { dialog: 'templates' }, summary: 'Opened Session Templates' }) },
      { k: 'View', n: 'Show Arrangement', kb: '⌘1', run: () => HX.setView('arrange') },
      { k: 'View', n: 'Show Session clips', kb: '⌘2', run: () => HX.setView('session') },
      { k: 'View', n: 'Show Mixer', kb: '⌘3', run: () => HX.setView('mixer') },
      { k: 'View', n: 'Show Review', kb: '⌘4', run: () => HX.setView('review') },
      { k: 'View', n: 'Show DJ Mode', kb: '⌘6', run: () => HX.setView('dj') },
      { k: 'View', n: 'Show Modular Rack', kb: '', run: () => HX.setView('modular') },
      { k: 'View', n: 'Show Loop Station', kb: '⌘9', run: () => executeAssistantUiAction({ action: 'set_view', params: { view: 'looper' }, summary: 'Switched to 32-Track Loop Station' }) },
      { k: 'View', n: 'Show Control Surface Companion (Push 3)', kb: '⌥⇧P', run: () => HX.setView('controller') },
      { k: 'View', n: 'Open Studio Settings', kb: '⌘,', run: () => executeAssistantUiAction({ action: 'open_dialog', params: { dialog: 'settings' }, summary: 'Opened Studio Settings' }) },
      { k: 'View', n: 'Open Guided Tour', kb: '', run: () => executeAssistantUiAction({ action: 'open_dialog', params: { dialog: 'tour' }, summary: 'Opened Guided Interactive Tour' }) },
      { k: 'View', n: 'Zoom to fit', kb: 'Z', run: () => { HX.setView('arrange'); HX.zoomFit(); } },
      { k: 'View', n: 'Toggle theme (light / dark)', kb: '⇧T', run: HX.toggleTheme },
      { k: 'View', n: 'Toggle Assistant', kb: '⌥⌘A', run: HX.toggleDock },
      { k: 'View', n: 'Toggle Devices / Clip panel', kb: '⌘⌥P', run: () => HX.toggleBottom() },
      { k: 'View', n: 'Toggle browser', kb: '⌘⌥B', run: () => { if (HX.toggleBrowser) HX.toggleBrowser(); else { HX.$('#app').classList.toggle('browser-min'); HX.arrange.dirty = true; } } },
      { k: 'View', n: 'Show keyboard shortcuts', kb: '?', run: HX.showHelp },
      { k: 'Edit', n: 'Undo', kb: '⌘Z', run: HX.undo },
      { k: 'Edit', n: 'Redo', kb: '⇧⌘Z', run: HX.redo },
      { k: 'Review', n: 'Scan session', kb: '', run: () => HX.runScan() },
      { k: 'Create', n: 'Arrange loops', kb: '', run: () => HX.arranger && HX.arranger.open() },
      { k: 'Create', n: 'Open HypnoJam (MRT3)', kb: '', run: () => executeAssistantUiAction({ action: 'open_dialog', params: { dialog: 'hypnojam' }, summary: 'Opened HypnoJam (MRT3)' }) },
      { k: 'Studio', n: 'Time Travel (Versions / Milestones)', kb: '', run: () => HX.studioTools && HX.studioTools.timeTravel() },
      { k: 'Studio', n: 'Save Time Travel Milestone', kb: '', run: () => HX.studioTools && HX.studioTools.saveMilestone() },
      { k: 'Studio', n: 'Amp & Tone Studio (Guitar / Bass Tone Match)', kb: '', run: () => HX.studioTools && HX.studioTools.ampStudio() },
      { k: 'Studio', n: 'Share & Mobile Collab (Bandmate Link)', kb: '', run: () => HX.studioTools && HX.studioTools.collab() },
      { k: 'AI', n: 'Voice Convert', kb: '', run: () => HX.studioTools && HX.studioTools.voiceConvert() },
      { k: 'AI', n: 'Deep Stem Separation (Explode Drums / Split Vocals)', kb: '', run: () => HX.studioTools && HX.studioTools.deepStems() },
      { k: 'AI', n: 'Human Feel Profile', kb: '', run: () => HX.studioTools && HX.studioTools.humanFeel() },
      { k: 'Engine', n: HX.mcp.connected ? 'Disconnect from engine' : 'Connect to engine (MCP)', kb: '', run: () => HX.$('#btnConnect').click() },
    ];
    HX.allTracks().forEach((t) => {
      c.push({ k: 'Track', n: 'Select ' + t.name, kb: '', run: () => HX.select(t.id) });
      if (!t.isMaster) { c.push({ k: 'Track', n: (t.mute ? 'Unmute ' : 'Mute ') + t.name, kb: '', run: () => HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name) }); c.push({ k: 'Track', n: (t.solo ? 'Unsolo ' : 'Solo ') + t.name, kb: '', run: () => HX.edit({ trackId: t.id, param: 'solo' }, !t.solo, (t.solo ? 'Unsolo ' : 'Solo ') + t.name) }); }
    });
    return c;
  }
  function match(name, q) {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const nw = name.toLowerCase().split(/[\s/()]+/);
    return words.every((w) => nw.some((x) => x.startsWith(w)));
  }
  function hl(name, q) {
    let out = HX.esc(name);
    q.toLowerCase().split(/\s+/).filter(Boolean).forEach((w) => { out = out.replace(new RegExp('(^|[\\s(/])(' + w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'i'), '$1<mark>$2</mark>'); });
    return out;
  }
  /* The list stands above the field, over the song. Inside a low chat (the bar at the bottom) its upper part was cut off,
     and with it the line that Enter runs: so it is placed on the window, and the chosen line is always in sight. */
  function placePal() {
    if (pal.hidden || !input.closest || !pal.querySelector) return;
    const field = input.closest('.as-input');
    if (!field || !field.getBoundingClientRect) return;
    const f = field.getBoundingClientRect();
    if (!(f.width > 0)) return;
    Object.assign(pal.style, { position: 'fixed', left: (f.left + 4) + 'px', right: 'auto', width: (f.width - 8) + 'px', top: 'auto',
      bottom: (window.innerHeight - f.top + 4) + 'px', maxHeight: Math.max(60, Math.min(320, f.top - 12)) + 'px' });
    const on = pal.querySelector('.pal-item.on');
    if (on && on.scrollIntoView) on.scrollIntoView({ block: 'nearest' });
  }
  function renderPal() {
    const q = input.value.trim();
    if (q.startsWith('/') && HX.chatSlash) {
      const sCtx = {
        view: (S.ui && S.ui.view) || 'arrange',
        busy: !!R.busy,
        queueCount: R.queue.length,
        stop: stopReply,
        newChat: startNewChat,
        undoTurn: undoLastTurn,
        clearQueue: () => realQueueOp('clear'),
        toggleThinking: () => { if (HX.chat && HX.chat.toggleThinking) HX.chat.toggleThinking(); if (tab === 'chat') renderBody(); },
      };
      const sc = HX.chatSlash.match(q, sCtx);
      palItems = sc.map((cmd) => ({ type: 'cmd', c: { k: '/' + cmd.name, n: cmd.desc, kb: cmd.key || '', run: () => cmd.run(q.split(/\s+/).slice(1).join(' '), sCtx) } }));
      palIdx = HX.clamp(palIdx, 0, Math.max(0, palItems.length - 1));
      pal.innerHTML = '';
      if (palItems.length) pal.append(h('div.pal-sec.label', null, 'Slash commands'));
      palItems.forEach((it, i) => {
        const row = h('div.pal-item' + (i === palIdx ? '.on' : ''), null, h('span.k', null, it.c.k), h('span', null, it.c.n), h('span.kb', null, it.c.kb));
        row.addEventListener('mousedown', (e) => { e.preventDefault(); palIdx = i; run(); });
        row.addEventListener('mousemove', () => { if (palIdx !== i) { palIdx = i; HX.$$('.pal-item', pal).forEach((r, k) => r.classList.toggle('on', k === i)); } });
        pal.append(row);
      });
      pal.hidden = !palOpen || !palItems.length;
      placePal();
      return;
    }
    const cmds = q ? commands().filter((c) => match(c.n, q)).slice(0, 8) : commands().slice(0, 7);
    palItems = cmds.map((c) => ({ type: 'cmd', c }));
    if (q) palItems.push({ type: 'ask', text: q });
    palIdx = HX.clamp(palIdx, 0, Math.max(0, palItems.length - 1));
    pal.innerHTML = '';
    if (!q) pal.append(h('div.pal-sec.label', null, 'Commands · type to filter, or ask anything'));
    palItems.forEach((it, i) => {
      const row = it.type === 'ask'
        ? h('div.pal-item.ask' + (i === palIdx ? '.on' : ''), null, h('span.k', null, 'Ask'), h('span', { html: '“' + HX.esc(it.text) + '”' }), h('span.kb', null, '⏎'))
        : h('div.pal-item' + (i === palIdx ? '.on' : ''), null, h('span.k', null, it.c.k), h('span', { html: hl(it.c.n, q) }), h('span.kb', null, it.c.kb));
      row.addEventListener('mousedown', (e) => { e.preventDefault(); palIdx = i; run(); });
      row.addEventListener('mousemove', () => { if (palIdx !== i) { palIdx = i; HX.$$('.pal-item', pal).forEach((r, k) => r.classList.toggle('on', k === i)); } });
      pal.append(row);
    });
    pal.hidden = !palOpen || !palItems.length;
    placePal();
  }
  function run() {
    const it = palItems[palIdx];
    const text = input.value;
    input.value = ''; palOpen = false; pal.hidden = true;
    /* refused (the last message is still being answered): what you typed stays in the box */
    if (!it) { if (text.trim() && HX.assistantAsk(text, { typed: true }) === false) input.value = text; return; }
    if (it.type === 'ask') { if (HX.assistantAsk(it.text, { typed: true }) === false) input.value = text; }
    else { it.c.run(); HX.info('Ran: ' + it.c.n); input.blur(); }
  }
  function bindInput() {
    let palMoved = false;
    /* the newest queued message, back in the field: it is yours again, so the app must not send it, too */
    function recallQueued() {
      const q = R.queue.pop();
      input.value = (q && q.text) || '';
      if (q && q.id) realQueueOp('remove', q.id);
      palOpen = false; palMoved = false; renderPal(); renderBody();
    }
    input.addEventListener('focus', () => { if (input.value.trim()) { palOpen = true; palIdx = 0; palMoved = false; renderPal(); } });
    input.addEventListener('input', () => { palOpen = !!input.value.trim(); palIdx = 0; palMoved = false; renderPal(); });
    input.addEventListener('blur', () => { palOpen = false; pal.hidden = true; palMoved = false; });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        palMoved = true;
        if (!palOpen || !palItems.length) { palOpen = true; palIdx = 0; renderPal(); }
        palIdx = Math.min(Math.max(0, palItems.length - 1), palIdx + 1);
        renderPal();
      }
      else if (e.key === 'ArrowUp') {
        if (!input.value.trim() && R.queue.length) {
          e.preventDefault();
          recallQueued();
          return;
        }
        e.preventDefault();
        palMoved = true;
        if (!palOpen || !palItems.length) { palOpen = true; palIdx = 0; renderPal(); }
        palIdx = Math.max(0, palIdx - 1);
        renderPal();
      }
      else if (e.key === 'Enter') { e.preventDefault(); if (!input.value.trim() && !palMoved) return; run(); }
      else if (e.key === 'Escape') {
        e.preventDefault();
        if (input.value) { input.value = ''; palMoved = false; renderPal(); }
        else if (R.queue.length) {
          recallQueued();
        }
        else input.blur();
      }
      e.stopPropagation();
    });
  }
  HX.focusAssistant = () => {
    const appEl = HX.$('#app');
    if (appEl && appEl.classList.contains('knobs-open')) {
      const kb = HX.$('#togControls');
      if (kb) kb.click();
    }
    if (HX.focusGuidedChat()) return;
    if (appEl && appEl.classList.contains('dock-min') && HX.toggleDock) HX.toggleDock();
    if (HX.showAssistantInClip) HX.showAssistantInClip();
    const doFocus = () => {
      if (appEl && appEl.classList.contains('as-solo-compact') && HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(true);
      if (input) { input.focus(); input.select(); }
      const asEl = HX.$('#assistant');
      if (asEl) {
        asEl.style.outline = '2px solid var(--ai, #aa9ee0)';
        asEl.style.outlineOffset = '-2px';
        setTimeout(() => { asEl.style.outline = ''; asEl.style.outlineOffset = ''; }, 900);
      }
    };
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(doFocus);
    else doFocus();
  };
  /* Puts words into the chat's own box for the person to finish and send: nothing is sent from here. False: there is no box. */
  HX.assistantDraft = (text) => {
    HX.focusAssistant();
    const host = guidedChat();
    const box = (host && host.querySelector && host.querySelector('.hx-chat-input')) || input;
    if (!box) return false;
    box.value = String(text || '');
    if (box === input) setTab('chat');
    box.dispatchEvent(new Event('input', { bubbles: true }));
    const caret = () => { box.focus(); if (box.setSelectionRange) box.setSelectionRange(box.value.length, box.value.length); };
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(caret); else caret();   /* after focusAssistant's own focus, which selects the words */
    return true;
  };
  /* Esc cancels the newest pending card when focus is not in a text field. Enter approves nothing from here: a card is
     approved by clicking its Approve button, or by Enter while that button has the focus (the button's own behaviour,
     with a held key ignored): never by an Enter that was meant for something else. */
  /* the conversation is on screen: the Assistant is not minimized, hidden for this view or folded to its title bar, and
     the Chat tab is the one showing */
  function chatShown() {
    if (tab !== 'chat') return false;
    try {
      if (body && typeof body.getClientRects === 'function') return body.getClientRects().length > 0 && body.clientHeight > 0;
    } catch (e) { /* a stand-in without layout */ }
    return true;
  }
  HX.cardKey = function (key) {
    if (key !== 'Escape') return false;
    if (!chatShown()) return false;                         /* Esc never declines a change you cannot see (minimized, History or Log showing) */
    if (R.pending) { const it = R.items.find((x) => x.id === R.pending.id); if (it) { realAnswer(it, false); return true; } }
    const c = lastPending(); if (!c) return false;
    cancel(c); return true;
  };

  HX.on('layoutMode', () => {
    const want = isSimpleLayoutActive() ? 'Switch to Advanced mode' : 'Switch to Simple mode';
    let changed = false;
    msgs.forEach((m) => {
      if (!m || !Array.isArray(m.chips)) return;
      m.chips = m.chips.map((c) => {
        if (c === 'Switch to Advanced mode' || c === 'Switch to Simple mode') {
          if (c !== want) changed = true;
          return want;
        }
        return c;
      });
    });
    if (changed && tab === 'chat') renderBody();
  });
  HX.on('history', () => { if (tab === 'chat') renderBody(); });
  function refreshViewSuggestions() {
    if (!body || !HX.chatSuggest || tab !== 'chat' || !R.on || R.busy || R.pending) return;
    const row = body.querySelector && body.querySelector('.as-quick-prompts');
    if (!row) return;
    const viewNow = (S.ui && S.ui.view) || 'arrange';
    const sug = viewChips(viewNow);
    row.setAttribute('aria-label', 'Suggestions for ' + viewNow);
    row.innerHTML = '';
    sug.forEach((c) => row.append(h('button.chip-btn', {
      type: 'button', title: c.why || c.label, 'data-suggest-id': c.id,
      onclick: () => { if (typeof c.run === 'function') c.run(HX.chatSuggest.buildContext({ view: viewNow })); else HX.assistantAsk(c.run); },
    }, c.label)));
  }
  HX.on('select', () => { nextSoon(); refreshViewSuggestions(); });
  HX.on('view', () => { refreshViewSuggestions(); });
  HX.on('chat-tools-changed', () => { refreshViewSuggestions(); });
  HX.on('session-light', nextSoon);
  ['view', 'layoutMode', 'bottom'].forEach((ev) => HX.on(ev, () => setTimeout(fitHead, 0)));
  HX.on('log', () => { if (tab === 'log') { clearTimeout(renderBody._t); renderBody._t = setTimeout(renderBody, 60); } });
  /* what the session is, in the chat's first line. It stays true while nobody has said anything yet: a file dropped into
     an empty song adds a track and its tempo after the line was written. */
  function sessionLine() {
    const n = S.session.tracks.length, r = S.session.returns.length;
    return {
      line: 'Now I can see <b>' + HX.esc(S.session.name) + '</b>: ' + n + ' track' + (n === 1 ? '' : 's') + (r ? ', ' + r + ' bus' + (r === 1 ? '' : 'es') : '') + ', ' + S.session.tempo + ' BPM.' + (n ? ' Ask by track name, for example “turn the ' + HX.esc(S.session.tracks[0].name.toLowerCase()) + ' down 2 dB”.' : ' Add a track, then ask about it by name.'),
      chips: (S.session.tracks[0] ? ['Turn the ' + S.session.tracks[0].name.toLowerCase() + ' down 2 dB', 'Mute the ' + S.session.tracks[0].name.toLowerCase()] : []),
    };
  }
  function freshenIntro() {
    const last = msgs[msgs.length - 1];
    if (!last || last.role !== 'ai' || !last.intro || !HX.mcp.connected || !S.session || announced !== S.session.name) return;
    const say = sessionLine();
    if (last.html === say.line) return;
    last.html = say.line; last.chips = say.chips;
    renderBody();
  }
  HX.on('tempo-change', freshenIntro);
  HX.on('session', () => { let closed = 0; cards.forEach((c) => { if (c.audition) stopAudition(c, 'the session was read again', false).catch(() => {}); if (c.state === 'pending') { c.state = 'cancelled'; closed++; } }); if (root && HX.mcp.connected) {
    if (greeting) { const gi = msgs.indexOf(greeting); if (gi >= 0) msgs.splice(gi, 1); greeting = null; }   /* the mock session's greeting is not true any more */
    if (announced !== S.session.name) {                  /* said once per session, again only when its name changes (a re-read says nothing) */
      announced = S.session.name;
      sys('Your song is open now.' + (closed ? ' The cards that were still open for the song before it were closed.' : ''));
      const say = sessionLine();
      ai(say.line, say.chips);
      msgs[msgs.length - 1].intro = true;
      nextUsed.clear(); milestoneAt = 0;                                /* another session: its own next steps */
    }
    freshenIntro();
    renderBody();
  } });
})();
