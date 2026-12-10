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
  let root, body, input, pal, tagEl, modeEl, expandBtn, workingPill, voiceBtn, speakBtn, voiceBar, voiceBarText, inputBoxEl, tab = 'chat', palItems = [], palIdx = 0, palOpen = false;
  let soloChatExpanded = false;
  let awaitingReplyPopup = false;
  let lastSpokenRealId = 0;
  const msgs = []; // { role, html | card }
  const cards = [];

  /* ── what's pending, for violet highlights elsewhere ── */
  const pendingOps = () => cards.filter((c) => c.state === 'pending').flatMap((c) => c.ops);
  HX.preview = {
    touches(tid, k) { const m = { vol: 'fader', pan: 'pan', send: 'send' }[k]; return pendingOps().some((o) => o.trackId === tid && o.param === m); },
    touchesDevice(tid, di) { return pendingOps().some((o) => o.trackId === tid && ((o.param === 'devParam' && o.key[0] === di) || (o.param === 'devOn' && o.key === di))); },
    touchesParam(tid, di, pi) { return pendingOps().some((o) => o.trackId === tid && o.param === 'devParam' && o.key[0] === di && o.key[1] === pi); },
    /* the value a pending change would set, or null (the mixer draws a dashed mark there) */
    target(tid, param) { const o = pendingOps().find((o) => o.trackId === tid && o.param === param); return o ? o.after : null; },
    clipGain(cid) {
      const o = pendingOps().find((o) => o.param === 'clipGain' && o.key === cid);
      if (!o) return null;
      const hit = HX.findClip(cid);
      return hit && hit.clip ? hit.clip.gainDb : null;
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
        HX.toggleDock && HX.toggleDock();
      },
    }, svg('M8 1.5l1.6 4.2 4.4.3-3.4 2.8 1.1 4.3L8 10.7l-3.7 2.4 1.1-4.3L2 6l4.4-.3z', true), 'Assistant');
    expandBtn = h('button.as-float-btn.as-expand-btn#asExpandBtn', {
      type: 'button',
      title: 'Show or collapse Assistant response drawer',
      'aria-label': 'Expand or collapse Assistant drawer',
      'aria-expanded': 'false',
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
        HX.openContextMenu(r.left, r.bottom + 4, [
          { header: R.on ? 'Assistant · Live' : 'Assistant · Demo' },
          { label: 'AI Chat', checked: curTab === 'chat', run: () => setTab('chat') },
          { label: 'Undo History', checked: curTab === 'history', run: () => setTab('history') },
          { label: 'Engine Log', checked: curTab === 'log', run: () => setTab('log') },
          { sep: true },
          { label: (window.HXVoice && window.HXVoice.isListening()) ? 'Stop Voice Mode (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')' : 'Voice Mode — Talk to Assistant (' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ')', checked: !!(window.HXVoice && window.HXVoice.isListening()), run: () => toggleVoice() },
          { label: 'Read Replies Aloud', checked: !!(window.HXVoice && window.HXVoice.isSpeakEnabled()), run: () => toggleSpeak() },
          { sep: true },
          { label: isFloat ? 'Dock window' : 'Float window', checked: isFloat, run: () => HX.toggleAssistantFloat && HX.toggleAssistantFloat() },
          { label: isBot ? 'Move to sidebar' : 'Move to bottom bar', run: () => { if (isFloat && HX.toggleAssistantFloat) HX.toggleAssistantFloat(false); HX.toggleAssistantBottomDock && HX.toggleAssistantBottomDock(); } },
        ], 'Assistant menu');
      },
    }, 'Menu ▾');
    const speakSvg = () => svg('M2.5 6.2h2.6L8.8 3.2v9.6L5.1 9.8H2.5zM11.2 5.4c1 .9 1 4.3 0 5.2M13 3.7c1.9 2 1.9 6.6 0 8.6', false);
    const micSvg = () => svg('M8 2a2.2 2.2 0 0 1 2.2 2.2v3.6a2.2 2.2 0 0 1-4.4 0V4.2A2.2 2.2 0 0 1 8 2zM4.2 7.8a3.8 3.8 0 0 0 7.6 0M8 11.6v2.6M5.8 14.2h4.4', false);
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
      if (inputBoxEl) inputBoxEl.classList.toggle('listening', !!active);
      if (voiceBar) {
        voiceBar.hidden = !active;
        if (voiceBarText) voiceBarText.textContent = label || 'Listening… speak to the Assistant';
      }
    }
    function toggleVoice() {
      if (!window.HXVoice) {
        HX.toast && HX.toast('Voice Mode script is not loaded.', 3000);
        return;
      }
      if (window.HXVoice.isListening()) {
        window.HXVoice.stop(false);
        setVoiceUi(false);
        return;
      }
      const appEl = HX.$('#app');
      if (appEl && appEl.classList.contains('dock-min') && HX.toggleDock) HX.toggleDock();
      if (HX.showAssistantInClip) HX.showAssistantInClip();
      if (appEl && appEl.classList.contains('as-solo-compact') && HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(true);
      setTab('chat');
      const ok = window.HXVoice.start({
        onStart: () => {
          setVoiceUi(true, 'Listening… speak now (click mic to send)');
          if (input) input.placeholder = 'Listening… speak now';
        },
        onPartial: (txt) => {
          if (input) input.value = txt;
          if (voiceBarText) voiceBarText.textContent = 'Hearing: “' + txt + '”';
        },
        onFinal: (txt) => {
          setVoiceUi(false);
          if (input) {
            input.value = '';
            input.placeholder = 'Ask, or type a command…';
          }
          if (txt && txt.trim()) HX.assistantAsk(txt.trim());
        },
        onEnd: () => {
          setVoiceUi(false);
          if (input) input.placeholder = 'Ask, or type a command…';
        },
        onError: (msg) => {
          setVoiceUi(false);
          if (input) input.placeholder = 'Ask, or type a command…';
          HX.toast && HX.toast(msg, 5000);
        },
      });
      if (!ok) setVoiceUi(false);
    }
    HX.toggleAssistantVoice = toggleVoice;
    HX.toggleAssistantSpeak = toggleSpeak;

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
    const headEl = h('div.as-head', null, titleBtn, modeEl, tagEl, workingPill, expandBtn, speakBtn, floatBtn, menuBtn, minBtn);
    root.append(headEl);
    body = h('div.as-body');
    root.append(body);
    pal = h('div.palette', { hidden: true });
    input = h('input', {
      placeholder: 'Ask, or type a command…',
      spellcheck: 'false',
      'data-info': 'Command palette + chat · ' + MOD + 'K · click mic or ' + (IS_MAC ? '⌥⇧V' : 'Alt+Shift+V') + ' for Voice Mode · ↑↓ choose · ⏎ run · Esc close',
      onfocus: () => {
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
    inputBoxEl = h('div.box', null, h('span.mode', null, '›'), input, voiceBtn, h('span.kbd', null, MOD + 'K'));
    const inputWrap = h('div.as-input', null, pal, voiceBar, inputBoxEl);
    root.append(inputWrap);
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function' && !HX._voiceKeyBound) {
      HX._voiceKeyBound = true;
      window.addEventListener('keydown', (e) => {
        if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && (e.code === 'KeyV' || String(e.key || '').toLowerCase() === 'v')) {
          e.preventDefault();
          if (HX.toggleAssistantVoice) HX.toggleAssistantVoice();
        }
      });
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
    const clampSoloH = (v) => {
      const sc = getScale();
      const vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
      const appH = measureChromeH('.appbar', Math.round(28 * sc));
      const topH = (app && app.classList.contains('top-min')) ? 0 : measureChromeH('.topbar', Math.round(66 * sc));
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
        };
        if (typeof requestAnimationFrame === 'function') asRoRaf = requestAnimationFrame(run);
        else run();
      });
      if (col) asRo.observe(col);
      const dev = HX.$('#devices');
      if (dev) asRo.observe(dev);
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
            soloChatExpanded = !soloChatExpanded;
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
                soloChatExpanded = false;
                syncSoloCompactState();
              }
              return;
            }
            if (!soloChatExpanded) {
              soloChatExpanded = true;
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
    HX.toggleAssistantFloat = (force, opts) => setFloating(typeof force === 'boolean' ? force : !(app && app.classList.contains('as-floating')), opts);

    /* Header pointer drag: drags when floating, OR auto-undocks into floating window when dragged > 7px from ANY dock */
    headEl.ondblclick = (e) => {
      if (e.target && e.target.closest && e.target.closest('#asFloatBtn, #asMenuBtn, #asMinBtn')) return;
      if (app && app.classList.contains('as-floating')) {
        setFloating(false);
        HX.toast && HX.toast('Assistant docked', 1400);
      }
    };
    headEl.onpointerdown = (e) => {
      if (isResizingAs) return;
      if (e.button !== 0) return;
      if (e.target && e.target.closest && e.target.closest('#asFloatBtn, #asMenuBtn, #asMinBtn, .as-resize, .as-w-resize, .as-float-resize, input, select')) return;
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
          if (!wasFloating) {
            setFloating(true, { rect: { x: baseX, y: baseY, w: initW, h: initH }, skipSave: false });
          }
        }
        applyFloatRect({ x: baseX + dx, y: baseY + dy, w: floatRect.w, h: floatRect.h });
      };
      const up = () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        headEl.classList.remove('dragging');
        if (dragging) {
          if (performance && performance.now) suppressTitleClickUntil = performance.now() + 180;
          saveFloatRect();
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
    HX.toggleAssistantBottomDock = (force, skipSave) => setBottomDock(typeof force === 'boolean' ? force : !app.classList.contains('as-bottom-dock'), !!skipSave);
    let userForcedChatInClip = false;
    let userForcedChatInView = false;
    const isReviewCompactEligible = () => {
      if (!app || !app.classList.contains('as-bottom-dock') || app.classList.contains('as-floating') || app.classList.contains('dock-min')) return false;
      const view = (S.ui && S.ui.view) || (app.dataset && app.dataset.view) || '';
      return view === 'review';
    };
    function syncSoloCompactState() {
      if (!app || !root) return;
      const inReviewBot = isReviewCompactEligible();
      const compact = inReviewBot && !soloChatExpanded && tab === 'chat';
      app.classList.toggle('as-solo-compact', compact);
      root.classList.toggle('as-compact-bar', compact);
      if (expandBtn) {
        expandBtn.hidden = !inReviewBot;
        expandBtn.textContent = soloChatExpanded ? '▾' : '▴';
        expandBtn.setAttribute('aria-expanded', String(!!soloChatExpanded));
      }
      if (workingPill) workingPill.hidden = !(compact && (awaitingReplyPopup || R.busy));
      if (HX.arrange) HX.arrange.dirty = true;
    }
    HX._syncAssistantCompact = syncSoloCompactState;
    HX.setSoloAssistantExpanded = (on) => {
      soloChatExpanded = !!on;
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
      const hideForView = view === 'record' || view === 'dj';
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
    ai('<b>' + HX.esc(S.session.name) + '</b> · ' + S.session.tracks.length + ' tracks, ' + S.session.tempo + ' BPM. Try one:', ['Make the lead vocal sit forward', 'More space on the harmonies', 'Check the vocal levels line to line', 'Turn the keys down 2 dB', 'Scan the mix']);
    greeting = msgs[msgs.length - 1];
    renderBody();
    const rafFit = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    rafFit(() => {
      fitDefaultHeight();
      const wantBot = HX.prefs ? HX.prefs.get('asBottomDock', true) : true;
      if (wantBot !== false) setBottomDock(true, true);
      if (HX.prefs && HX.prefs.get('asFloating', false) === true) setFloating(true, { skipSave: true });
      reclampDocked();
      syncClipChatVisibility();
    });
  };
  function svg(d, fill) { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 16 16'); s.innerHTML = '<path d="' + d + '" fill="' + (fill ? 'currentColor' : 'none') + '" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round"/>'; return s; }
  function setTab(t) {
    tab = t;
    if (modeEl) {
      modeEl.textContent = t === 'history' ? 'History' : t === 'log' ? 'Log' : '';
      modeEl.hidden = t === 'chat';
    }
    if (t !== 'chat' && HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(true);
    else if (HX.setSoloAssistantExpanded) HX.setSoloAssistantExpanded(soloChatExpanded);
    HX.syncPanelToggles && HX.syncPanelToggles();
    renderBody();
  }
  HX.getAssistantTab = () => tab;
  HX.setAssistantTab = (t) => setTab(t);
  HX.showHistory = () => {
    const app = HX.$('#app');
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
  HX.toggleDock = () => { const on = HX.$('#app').classList.toggle('dock-min'); HX.prefs.set('dockMin', !!on); HX.arrange.dirty = true; HX._syncAssistantCompact && HX._syncAssistantCompact(); HX.syncPanelToggles && HX.syncPanelToggles(); fitAfterBottomChange(); };

  /* ── messages ── */
  function sys(text) { msgs.push({ role: 'sys', html: HX.esc(text) }); }
  function me(text) { msgs.push({ role: 'me', html: HX.esc(text) }); }
  let greeting = null, announced = '';   /* the demo greeting (dropped once the engine is connected) and the session name last announced */
  function ai(html, chips, reads) { msgs.push({ role: 'ai', html, chips, reads }); }
  function renderBody() {
    if (!body) return;
    body.innerHTML = '';
    if (tab === 'chat' && R.on) { renderReal(); body.scrollTop = body.scrollHeight; return; }
    if (tab === 'history') {
      if (HX.renderHistory) HX.renderHistory(body);
      return;
    }
    if (tab === 'log') {
      const log = h('div.log');
      if (!S.log.length) log.append(h('div.msg.sys', null, 'No engine calls yet. Press Space, move a fader, or approve a change.'));
      S.log.slice(-200).forEach((r) => log.append(h('div.row', null, h('span.ts', null, r.ts), h('span.src.' + r.src, null, r.src === 'mcp' ? 'MCP' : r.src === 'err' ? 'ERR' : 'mock'), h('span.body', null, r.text))));
      body.append(log);
    } else msgs.forEach((m) => body.append(m.card ? cardEl(m.card) : msgEl(m)));
    body.scrollTop = body.scrollHeight;
  }
  function msgEl(m) {
    const el = h('div.msg.' + m.role, { html: m.html });
    if (m.typing) el.innerHTML = '<span class="typing"><i></i><i></i><i></i></span>';
    /* what the Assistant read before answering, so you can see what its reply is based on */
    if (m.reads && m.reads.length) el.prepend(h('div.reads', null, m.reads.map((r) => h('span', null, r.label || r.tool))));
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
      el.append(h('details', null, h('summary', null, (HX.mcp.connected ? 'MCP calls to the engine' : 'MCP calls (mock: logged, not sent)') + ' · ' + n), h('pre', null, calls)));
    }
    if (c.note) el.append(h('div', { style: { padding: '4px 8px', color: 'var(--tx2)', fontSize: '10.5px', borderBottom: '1px solid var(--line)' } }, c.note));
    if (c.state === 'pending' && n) {
      const cb = h('input', { type: 'checkbox', onchange: (e) => (c.snapFirst = e.target.checked) });
      cb.checked = !!c.snapFirst;
      el.append(h('div.card-o', null, h('label', null, cb, 'Save a snapshot first ', h('span.mono', null, 'session_quick_snapshot')), h('span', null, 'Approving makes one undo step in this view (' + MOD + 'Z).')));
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
    if (c.state !== 'pending') return;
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
    if (c.action) { c.result = (await c.action()) || 'Done'; }
    else {
      const top = S.history[S.history.length - 1];
      await HX.commit('Assistant: ' + c.title, c.ops.map((o) => Object.assign({}, o)), 'assistant');
      const now = S.history[S.history.length - 1];
      c.hist = now !== top ? now : null;                 /* a commit that pushed nothing leaves nothing to undo (never the user's earlier edit) */
      if (!c.hist) c.result = 'Nothing changed';
    }
    HX.emit('preview'); renderBody();
    HX.emit('assistant', { what: 'answered', how: 'approved' });
    if (c.after) setTimeout(() => { ai(c.after); renderBody(); }, 350);
  }
  async function cancel(c) {
    if (c.state !== 'pending') return;
    if (c.audition) await stopAudition(c, 'cancelled');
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

  function brain(text) {
    const q = text.toLowerCase().trim();
    const lead = T('Lead Vocal'), h1 = T('Harmony 1'), h2 = T('Harmony 2');
    const num = q.match(/(-?\d+(?:\.\d+)?)\s*(db|decibel)?/);

    if (/^(help|what can you do|\?)/.test(q)) return { say: 'In this demo I understand a few requests, and I always show the change before making it:', chips: ['Make the lead vocal sit forward', 'More space on the harmonies', 'Tighten the drums', 'Clean up the low end', 'Find my best loops and put them in Session view', 'Widen the harmonies', 'Mute the guitar', 'Undo that'] };

    if (/undo/.test(q)) {
      const hst = S.history[S.history.length - 1];
      if (!hst) return { say: 'There is nothing to undo yet.' };
      return { say: 'The last change was <b>' + HX.esc(hst.label) + '</b>. Undo it?', card: { title: 'Undo “' + hst.label + '”', ops: [], action: async () => { await HX.undo(); return 'Undone'; } } };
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

    /* ── Multi-Model AI Listener Reports & interactive Review Findings bridge ── */
    if (/gemini\s*listener|google\s*listener|digital\s*hearing|submit.*listener|ai\s*listeners?|tinymu|music\s*flamingo|qwen\s*3?-?omni|gemini\s*4\s*(carbon|hydrogen)|mir\s*(pipeline|tagging|embedding)|hybrid\s*listener/.test(q)) {
      const song = (S.session && S.session.name) || 'Current Track';
      const fs = (S.findings || []);
      const hi = fs.filter((f) => f.sev === 'high' && f.status === 'open').length;
      const med = fs.filter((f) => f.sev === 'med' && f.status === 'open').length;
      const catalog = HX.LISTENER_MODELS || [];
      const bracketMatch = q.match(/\[([^\]]+)\]/);
      let picked = [];
      if (bracketMatch) {
        const ids = bracketMatch[1].split(/[\s,]+/).filter(Boolean);
        picked = ids.map((id) => catalog.find((m) => m.id === id)).filter(Boolean);
      }
      if (!picked.length) {
        const byName = catalog.filter((m) => new RegExp(m.id.replace(/[-_]/g, '[-\\s_]?') + '|' + m.chip.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i').test(q));
        picked = byName.length ? byName : catalog.slice(0, 3);
      }
      const perModelHtml = picked.map((m) => {
        const rep = m.report ? m.report(song) : { headline: m.name, notes: [m.help], priority: '' };
        return '• <b>' + HX.esc(m.chip) + '</b>: ' + HX.esc(rep.notes[0] || rep.headline);
      }).join('<br>');
      const hasTiny = picked.some((m) => m.id === 'tinymu-229m');
      return {
        say: '<b>Combined AI Listener Summary (' + picked.length + ' model' + (picked.length === 1 ? '' : 's') + ')</b> for <b>' + HX.esc(song) + '</b>:<br>'
          + perModelHtml + '<br>'
          + (hasTiny ? '<b>Arrangement View updated:</b> TinyMU added labeled song sections with scales &amp; chord progressions (Am / A Dorian).<br>' : '')
          + (fs.length
            ? ('Cross-matched with <b>' + fs.length + ' Review findings</b> (' + hi + ' high, ' + med + ' medium open). Switch tabs in the <b>AI Listener Reports</b> strip above to read each model’s full notes separately.')
            : 'Click <b>Scan session</b> to generate A/B-able fixes and individual model reports.'),
        chips: fs.length
          ? ['Summarize open findings', 'Approve all high-priority findings', 'Focus finding #1', 'Apply approved findings']
          : ['Scan the mix'],
      };
    }
    const rvApi = HX.reviewApi;
    if (rvApi && (S.findings || []).length) {
      const fs = S.findings;
      const numMatch = q.match(/(?:finding\s*#?|#)\s*(\d+)/i);
      const idx = numMatch ? (parseInt(numMatch[1], 10) - 1) : -1;
      if (/approve.*(all|high)|fix.*high/.test(q)) {
        const n = rvApi.approveHigh();
        return {
          say: n ? ('Approved <b>' + n + ' high-priority finding' + (n === 1 ? '' : 's') + '</b> in Review. Ready to write them into a new snapshot or keep inspecting:') : 'All high-priority findings are already handled.',
          chips: ['Apply approved findings', 'Summarize open findings', 'Run Hybrid Listener'],
        };
      }
      if (/apply\s*(approved|findings|fixes)/.test(q)) {
        const n = rvApi.applyApproved();
        return {
          say: n ? ('Applied <b>' + n + ' approved fix' + (n === 1 ? '' : 'es') + '</b> into a new HypnoMix snapshot in Review.') : 'No findings are approved yet. Approve one or more findings first:',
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
          chips: ['Approve finding #' + (idx + 1), 'A/B finding #' + (idx + 1), 'Skip finding #' + (idx + 1), 'Run Hybrid Listener'],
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
          chips: open.length ? ['Focus finding #' + (fs.indexOf(open[0]) + 1), 'Approve all high-priority findings', 'Run Hybrid Listener', 'Rescan mix'] : ['Apply approved findings', 'Run Hybrid Listener'],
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
    if (/(lead|vocal|vox).*(forward|louder|up|buried|sit|front|quiet|lost)|(louder|forward|up).*(lead|vocal|vox)/.test(q)) {
      if (HX.mcp.connected) {
        if (!lead) return { say: 'I have not measured the vocal balance on this session yet. Run a scan in <b>Review</b> (⌘4) to check it.' };
        return { say: 'I have not measured the vocal balance on this session yet — run a scan in <b>Review</b> (⌘4) for measured levels, or I can lift <b>' + HX.esc(lead.name) + '</b> by 1.5 dB now.', card: { title: 'Bring ' + lead.name + ' forward', ops: [fader(lead, lead.faderDb + 1.5)] }, reads: [readTrack(lead)].filter(Boolean) };
      }
      const ops = [fader(lead, lead.faderDb + 1.5)];
      const hc = clipOp(h1, 'Chorus 1 hi', -2.4); if (hc) ops.push(hc);
      return { say: 'The lead is about 1.5 dB shy of the band in the choruses. I would lift its fader 1.5 dB. Harmony 1 already overshadows the lead in Chorus 1, so I would pull just that clip down to sit 1.5 dB under the melody; the other harmonies are fine and stay put.', card: { title: 'Bring the lead forward', ops }, reads: [readTrack(lead), readTrack(h1), readTrack(h2)].filter(Boolean) };
    }
    if (/reverb|space|wet|depth|ambien|room/.test(q)) {
      const rv = HX.allTracks().find((t) => t.isReturn);
      const ops = [sendOp(h1, h1.sends[0].db + 3), sendOp(h2, h2.sends[0].db + 3), sendOp(lead, lead.sends[0].db + 1.5)];
      const d = rv && devOp(rv, 'ACE Reverb', 'Decay', 2.8); if (d) ops.push(d);
      return { say: 'More space without washing out the words: more send on both harmonies, a touch on the lead, and a slightly longer tail on the Reverb return.', card: { title: 'More space on the harmonies', ops }, reads: [readTrack(h1), readTrack(h2), readTrack(rv)].filter(Boolean) };
    }
    if (/wid|stereo|pan/.test(q) && !findTrack(q.replace(/harmon(y|ies)/, ''))) {
      const g = T('Guitar');
      return { say: 'Spreading the harmonies further apart and nudging the guitar out of the lead’s way:', card: { title: 'Widen the harmonies', ops: [{ trackId: h1.id, param: 'pan', after: -0.5 }, { trackId: h2.id, param: 'pan', after: 0.5 }, { trackId: g.id, param: 'pan', after: 0.56 }] }, reads: [readTrack(h1), readTrack(h2), readTrack(g)].filter(Boolean) };
    }
    if (/drum|kick|snare|punch|tight/.test(q) && !/mute|solo/.test(q) && !/\b(down|up|louder|quieter|lower|raise|boost|cut)\b|\d\s*db/.test(q)) {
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
    if (t && /(down|quieter|lower|reduce|cut|up|louder|raise|boost|set|to\s+-?\d)/.test(q)) {
      let db;
      if (/\bto\s+(-?\d+(\.\d+)?)/.test(q)) db = parseFloat(q.match(/\bto\s+(-?\d+(?:\.\d+)?)/)[1]);
      else { const amt = num ? Math.abs(parseFloat(num[1])) : 1.5; db = t.faderDb + (/(down|quieter|lower|reduce|cut)/.test(q) ? -amt : amt); }
      db = HX.clamp(db, -60, 6);
      return { say: 'Setting <b>' + HX.esc(t.name) + '</b> from ' + HX.fmtDb(t.faderDb) + ' to ' + HX.fmtDb(db) + ' dB.', card: { title: t.name + ' volume', ops: [fader(t, db)] }, reads: [readTrack(t)].filter(Boolean) };
    }
    if (t) return { say: 'What would you like to do with <b>' + HX.esc(t.name) + '</b>?', chips: ['Turn the ' + t.name.toLowerCase() + ' down 2 dB', 'Mute the ' + t.name.toLowerCase(), 'Solo the ' + t.name.toLowerCase()] };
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
  const R = { on: false, total: 0, items: [], pending: null, busy: false, label: '', why: '', ranDaw: false, ranTools: [] };
  HX.realAssistant = R;
  HX._assistant = { realCard, realAnswer, propose, audition, approve, cancel, cards, brain, commands };      /* a seam for the tests (tests/test_daw_assistant.py runs this file with stand-ins) */
  function setTag() {
    if (!tagEl) return;
    tagEl.textContent = R.on ? 'LIVE' : 'DEMO';
    tagEl.dataset.info = R.on ? 'The app’s Assistant (' + R.label + '): it reads the session through the engine and asks before every change. Same conversation as the Assistant tab.'
      : 'Scripted demo replies' + (R.why ? ' (' + R.why + ')' : '') + '. The edits they propose are real ops.';
  }
  function readyProvider(st) {
    const s = st && st.settings, p = s && s.providers.find((x) => x.id === s.provider);
    return p && (p.no_key || p.key_hint) && p.model ? p : null;
  }
  async function realPoll(full) {
    if (!HX.api.inApp) return;
    let st;
    try { st = await HX.api.get('/api/chat/state?since=' + (full ? 0 : R.total)); } catch (e) { return; }
    const p = readyProvider(st), on = !!p && HX.mcp.connected;
    R.why = !p ? 'no model key: set one in the Assistant tab' : !HX.mcp.connected ? 'the engine is not connected' : '';
    if (!full && st.total < R.total) { R.total = 0; return realPoll(true); }   // a new conversation (another tab reset it)
    if (full) R.items = [];
    R.items.push(...st.items);
    if (!full && st.items.some((x) => x.kind === 'ask')) HX.emit('assistant', { what: 'card' });
    if (full) {
      lastSpokenRealId = R.items.length;
    } else if (window.HXVoice && window.HXVoice.isSpeakEnabled() && st.items && st.items.length) {
      const fresh = st.items.filter((x) => x.kind === 'assistant' || x.kind === 'ask');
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
    /* a card answered, or the turn finished: read every item again (a card's state is updated in place) */
    if (!full && ((R.busy && !st.busy) || ((R.pending && R.pending.id) || null) !== ((st.pending && st.pending.id) || null))) return realPoll(true);
    const changed = full || st.items.length || on !== R.on || st.busy !== R.busy || JSON.stringify(st.pending) !== JSON.stringify(R.pending);
    const finished = R.busy && !st.busy;
    R.total = st.total; R.busy = st.busy; R.pending = st.pending; R.label = p ? p.label + ' · ' + p.model : '';
    if (awaitingReplyPopup && st.items && st.items.some((x) => x.kind === 'assistant' || x.kind === 'ask')) {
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
    if (changed && tab === 'chat') renderBody();
  }
  /* fast only while the Assistant works or waits for you; slow when idle (another tab may still write to it) */
  (function loop() { setTimeout(() => realPoll(false).finally(loop), R.busy || R.pending ? 700 : 2500); })();
  setTimeout(() => realPoll(true), 500);
  function md(t) {
    let x = HX.esc(t);
    x = x.replace(/```([\s\S]*?)```/g, (m, c) => '<code>' + c.replace(/^\w*\n/, '') + '</code>');
    x = x.replace(/`([^`\n]+)`/g, '<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>');
    return x.split('\n').map((l) => /^\s*#{1,6} /.test(l) ? '<b>' + l.replace(/^\s*#{1,6} /, '') + '</b>' : /^\s*[-*] /.test(l) ? '• ' + l.replace(/^\s*[-*] /, '') : l).join('<br>');
  }
  function renderReal() {
    const promptChips = ['Summarize this mix', 'Check the vocal levels', 'What needs EQ cleanup?', 'Balance drums & bass', 'Scan the mix'];
    if (!R.items.length) body.append(msgEl({ role: 'ai', html: '<b>' + HX.esc(R.label || 'Assistant') + '</b> · Ask anything about this session:', chips: promptChips }));
    R.items.forEach((it) => {
      if (it.kind === 'user') body.append(h('div.msg.me', null, it.text));
      else if (it.kind === 'assistant') body.append(h('div.msg.ai', { html: md(it.text) }));
      else if (it.kind === 'tool') body.append(h('div.tool-line', null, '↳ ' + it.text));
      else if (it.kind === 'ask') body.append(realCard(it));
      else body.append(h('div.msg.sys', null, it.text));
    });
    if (R.items.length && !R.busy && !R.pending) {
      body.append(h('div.chips.as-quick-prompts', { style: { marginTop: '6px' } }, promptChips.map((c) => h('button.chip-btn', { onclick: () => HX.assistantAsk(c) }, c))));
    }
    if (R.busy && !R.pending) body.append(h('div.msg.ai', { html: '<span class="typing"><i></i><i></i><i></i></span>' }));
  }
  /* One card of the real Assistant: what it will do in plain words, what it changes (before → after), the exact call under a
     disclosure, what undo can do for it, and the real outcome once answered (approved and done, failed, cancelled...). */
  function realCard(it) {
    const live = R.pending && R.pending.id === it.id, daw = it.what === 'daw', hear = it.what === 'listen', scan = it.what === 'scan', budget = it.what === 'budget', measure = it.what === 'measure';
    const cls = live ? '' : it.answer === 'ran' ? '.done' : it.answer === 'failed' ? '.failed' : '.cancelled';
    const el = h('div.card' + cls);
    it._seen = it._seen || Date.now();
    const title = daw ? (it.title || it.tool) : scan ? (it.title || 'Save the session and scan it') : budget ? (it.title || 'This message has used a lot: keep going?') : measure ? (it.title || 'Measure the mix') : hear ? 'Listen to the song' : 'Run a HypnoMix command';
    el.append(h('div.card-h', null, h('b', null, title), h('small', null, daw ? 'engine call' : budget ? 'tokens' : scan ? 'scan' : measure ? 'measure' : 'HypnoMix')));
    if ((daw || scan || budget || measure) && it.summary) el.append(h('p', { style: { margin: '6px 8px', color: 'var(--tx2)', fontSize: '11px' } }, it.summary));
    /* what it changes, read from the engine just before the card was shown: before → after */
    if ((it.rows || []).length) el.append(h('table.rows', null, it.rows.map((r) => {
      const i = String(r.what).lastIndexOf(' · '), tk = i > 0 ? r.what.slice(0, i) : r.what, pm = i > 0 ? r.what.slice(i + 3) : '';
      return h('tr', null, h('td.tk', null, tk), h('td.pm', null, pm), h('td.v', null, String(r.before)), h('td.arrow', null, '→'), h('td.v.after', null, String(r.after)));
    })));
    if (daw) el.append(h('details', null, h('summary', null, 'The exact call to the engine'), h('pre', null, it.tool + ' ' + JSON.stringify(it.arguments || {}, null, 1))));
    else if (!budget && !measure) el.append(h('pre', null, it.text));
    const foot = h('div.card-f');
    if (live) {
      const note = daw ? 'nothing changes until you approve · ' + (it.undo_text || 'check the card before you approve')
        : hear ? 'a reduced mono copy of this song only' : scan ? 'saves the session; the scan itself changes nothing' : measure ? 'the file is temporary; any tried setting is put back' : budget ? 'Keep going gives it another token allowance' : 'writes a new file, never over yours';
      foot.append(h('span.note', null, note));
      /* Approve is a plain button: Enter approves only while it has focus (and not as a held key, nor in the first moments
         after the card appears); there is no key that approves a card you have not looked at */
      foot.append(h('button.btn.ai', { 'data-approve': '1', onkeydown: noRepeat, onclick: (e) => { if (tooSoon(e, it._seen)) return; realAnswer(it, true); } },
        daw || scan || measure ? 'Approve' : budget ? 'Keep going' : hear ? 'Send it' : 'Run it'),
        h('button.btn', { onclick: () => realAnswer(it, false) }, (daw || scan || measure ? 'Cancel' : budget ? 'Stop here' : 'Don’t') + ' ', h('kbd', null, 'Esc')));
    } else {
      const said = it.answer === 'sending' ? 'Approved · sending it to the engine…'
        : it.answer === 'ran' ? (daw ? 'Approved · applied in the engine' + (it.now ? ' · reads back: ' + it.now : '') : budget ? 'You said keep going' : scan ? 'Approved · saved and scanned' : measure ? 'Measured · ' + (it.now || '') : 'Done')
        : it.answer === 'failed' ? 'Approved, but the engine said: ' + (it.error || 'it failed') + (/may or may not/.test(it.error || '') ? '' : ' · nothing changed')
        : it.answer === 'declined' ? (budget ? 'Stopped' : 'Cancelled · nothing changed')
        : it.answer === 'expired' ? 'Expired unanswered · nothing changed' : 'Not waiting any more';
      foot.append(h('span.state', null, said));
    }
    el.append(foot);
    return el;
  }
  async function realAnswer(it, ok) {
    if (it._sent) return;                                   /* one click, one answer */
    it._sent = true;
    try { await HX.api.post('/api/chat/answer', { id: it.id, ok: ok === true, digest: it.digest || (R.pending && R.pending.id === it.id ? R.pending.digest : undefined) }); }
    catch (e) { it._sent = false; HX.toast(e.message, 3000); return; }
    it.answer = ok ? (it.what === 'daw' ? 'sending' : 'ran') : 'declined';
    /* a measurement tries settings and puts them back: read the mix again too, or the page can keep showing a tried value */
    if (ok && (it.what === 'daw' || it.what === 'measure')) { R.ranDaw = true; R.ranTools.push(it.what === 'daw' ? it.tool : 'track_set_ (tried, then put back)'); }
    R.pending = null; renderBody(); realPoll(false);
    HX.emit('assistant', { what: 'answered', how: ok ? 'approved' : 'cancelled' });
  }
  /* after approved engine calls: read the mix again, so faders, mutes, sends and plug-ins show what the engine has */
  async function refreshFromEngine(full) {
    if (!HX.mcp.connected) return;
    try {
      if (full === 'all') { await HX.loadFromEngine(); return; }
      const tl = await HX.mcp.tracksList(), routes = (tl && tl.tracks) || [];
      const real = HX.allTracks().filter((t) => t.real);
      if (routes.length !== real.length || routes.some((r) => !HX.track(r.id))) { await HX.loadFromEngine(); return; }
      for (const t of real) {
        const ti = await HX.mcp.trackInfo(t.id);
        /* a plug-in added, removed or moved: read the whole session again (the device chain is built there) */
        const was = t.devices.filter((d) => d.real).map((d) => d.index + d.name).join('|');
        if ((ti.plugins || []).map((p) => p.index + (p.displayName || p.name)).join('|') !== was) { await HX.loadFromEngine(); return; }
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

  HX.assistantAsk = function (text) {
    if (!text.trim()) return;
    HX.emit('assistant', { what: 'asked' });                 // the guided tours listen for these (what: asked, card, hear, answered)
    if (R.on) {
      if (HX.$('#app').classList.contains('dock-min')) HX.toggleDock();
      setTab('chat');
      if (R.busy) { HX.toast('The Assistant is still working on the last message'); return; }
      awaitingReplyPopup = true;
      R.busy = true;
      if (workingPill && HX.$('#app') && HX.$('#app').classList.contains('as-solo-compact')) workingPill.hidden = false;
      renderBody();
      HX.api.post('/api/chat/send', { text, view: S.ui && S.ui.view }).then(() => realPoll(false)).catch((e) => { awaitingReplyPopup = false; R.busy = false; if (workingPill) workingPill.hidden = true; HX.toast(e.message, 3600); renderBody(); });
      return;
    }
    if (HX.$('#app').classList.contains('dock-min')) HX.toggleDock();
    setTab('chat');
    awaitingReplyPopup = true;
    if (workingPill && HX.$('#app') && HX.$('#app').classList.contains('as-solo-compact')) workingPill.hidden = false;
    me(text);
    const typing = { role: 'ai', html: '', typing: true };
    msgs.push(typing); renderBody();
    setTimeout(() => {
      msgs.splice(msgs.indexOf(typing), 1);
      let r;
      try { r = brain(text); } catch (e) { r = { say: 'That scripted reply was written for the mock session’s tracks (Lead Vocal, Harmony 1/2, …), which this session does not have. Track-named requests work anywhere: try “turn the ' + HX.esc((S.session.tracks[0] || S.session.master).name.toLowerCase()) + ' down 2 dB”.' }; }
      readFirst(r.reads).then(() => {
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
      { k: 'Assistant', n: 'Voice Mode (Talk to Assistant)', kb: IS_MAC ? '⌥⇧V' : 'Alt+Shift+V', run: () => HX.toggleAssistantVoice && HX.toggleAssistantVoice() },
      { k: 'Assistant', n: 'Toggle Read Replies Aloud', kb: '', run: () => HX.toggleAssistantSpeak && HX.toggleAssistantSpeak() },
      { k: 'Transport', n: 'Play / Stop', kb: 'Space', run: HX.toggle },
      { k: 'Transport', n: 'Go to start', kb: 'Home', run: () => HX.locate(0) },
      { k: 'Transport', n: 'Toggle loop', kb: 'L', run: HX.toggleLoop },
      { k: 'Transport', n: 'Toggle metronome', kb: 'K', run: () => HX.toggleMetro() },
      { k: 'View', n: 'Show Arrangement', kb: '⌘1', run: () => HX.setView('arrange') },
      { k: 'View', n: 'Show Session clips', kb: '⌘2', run: () => HX.setView('session') },
      { k: 'View', n: 'Show Mixer', kb: '⌘3', run: () => HX.setView('mixer') },
      { k: 'View', n: 'Show Review', kb: '⌘4', run: () => HX.setView('review') },
      { k: 'View', n: 'Zoom to fit', kb: 'Z', run: () => { HX.setView('arrange'); HX.zoomFit(); } },
      { k: 'View', n: 'Toggle theme (light / dark)', kb: '⇧T', run: HX.toggleTheme },
      { k: 'View', n: 'Toggle Assistant', kb: '⌥⌘A', run: HX.toggleDock },
      { k: 'View', n: 'Toggle Devices / Clip panel', kb: '⌘⌥P', run: () => HX.toggleBottom() },
      { k: 'View', n: 'Toggle browser', kb: '⌘⌥B', run: () => { if (HX.toggleBrowser) HX.toggleBrowser(); else { HX.$('#app').classList.toggle('browser-min'); HX.arrange.dirty = true; } } },
      { k: 'View', n: 'Show keyboard shortcuts', kb: '?', run: HX.showHelp },
      { k: 'Edit', n: 'Undo', kb: '⌘Z', run: HX.undo },
      { k: 'Edit', n: 'Redo', kb: '⇧⌘Z', run: HX.redo },
      { k: 'HypnoMix', n: 'Scan session', kb: '', run: () => HX.runScan() },
      { k: 'HypnoMix', n: 'Arrange loops', kb: '', run: () => HX.arranger && HX.arranger.open() },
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
  function renderPal() {
    const q = input.value.trim();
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
  }
  function run() {
    const it = palItems[palIdx];
    const text = input.value;
    input.value = ''; palOpen = false; pal.hidden = true;
    if (!it) { if (text.trim()) HX.assistantAsk(text); return; }
    if (it.type === 'ask') HX.assistantAsk(it.text);
    else { it.c.run(); HX.info('Ran: ' + it.c.n); input.blur(); }
  }
  function bindInput() {
    let palMoved = false;
    input.addEventListener('focus', () => { if (input.value.trim()) { palOpen = true; palIdx = 0; palMoved = false; renderPal(); } });
    input.addEventListener('input', () => { palOpen = !!input.value.trim(); palIdx = 0; palMoved = false; renderPal(); });
    input.addEventListener('blur', () => { palOpen = false; pal.hidden = true; palMoved = false; });
    input.addEventListener('input', () => { palOpen = true; palIdx = 0; palMoved = false; renderPal(); });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') { e.preventDefault(); palMoved = true; palIdx = Math.min(palItems.length - 1, palIdx + 1); renderPal(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); palMoved = true; palIdx = Math.max(0, palIdx - 1); renderPal(); }
      else if (e.key === 'Enter') { e.preventDefault(); if (!input.value.trim() && !palMoved) return; run(); }
      else if (e.key === 'Escape') { e.preventDefault(); if (input.value) { input.value = ''; palMoved = false; renderPal(); } else input.blur(); }
      e.stopPropagation();
    });
  }
  HX.focusAssistant = () => {
    const appEl = HX.$('#app');
    if (appEl && appEl.classList.contains('knobs-open')) {
      const kb = HX.$('#togControls');
      if (kb) kb.click();
    }
    if (appEl && appEl.classList.contains('dock-min') && HX.toggleDock) HX.toggleDock();
    if (HX.showAssistantInClip) HX.showAssistantInClip();
    const doFocus = () => {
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
  /* Esc cancels the newest pending card when focus is not in a text field. Enter approves nothing from here: a card is
     approved by clicking its Approve button, or by Enter while that button has the focus (the button's own behaviour,
     with a held key ignored): never by an Enter that was meant for something else. */
  HX.cardKey = function (key) {
    if (key !== 'Escape') return false;
    if (R.on && R.pending) { const it = R.items.find((x) => x.id === R.pending.id); if (it) { realAnswer(it, false); return true; } }
    const c = lastPending(); if (!c) return false;
    cancel(c); return true;
  };

  HX.on('history', () => { if (tab === 'chat') renderBody(); });
  HX.on('log', () => { if (tab === 'log') { clearTimeout(renderBody._t); renderBody._t = setTimeout(renderBody, 60); } });
  HX.on('session', () => { cards.forEach((c) => { if (c.audition) stopAudition(c, 'the session was read again', false).catch(() => {}); if (c.state === 'pending') c.state = 'cancelled'; }); if (root && HX.mcp.connected) {
    if (greeting) { const gi = msgs.indexOf(greeting); if (gi >= 0) msgs.splice(gi, 1); greeting = null; }   /* the mock session's greeting is not true any more */
    if (announced !== S.session.name) {                  /* said once per session, again only when its name changes (a re-read says nothing) */
      announced = S.session.name;
      sys('Connected to the engine. Cards from the mock session were closed.');
      const n = S.session.tracks.length, r = S.session.returns.length;
      ai('Now I can see <b>' + HX.esc(S.session.name) + '</b>: ' + n + ' track' + (n === 1 ? '' : 's') + (r ? ', ' + r + ' bus' + (r === 1 ? '' : 'es') : '') + ', ' + S.session.tempo + ' BPM.' + (n ? ' Ask by track name, for example:' : ' Add a track, then ask about it by name.'), (S.session.tracks[0] ? ['Turn the ' + S.session.tracks[0].name.toLowerCase() + ' down 2 dB', 'Mute the ' + S.session.tracks[0].name.toLowerCase()] : []), [{ tool: 'session_get_info', label: 'session_get_info' }, { tool: 'tracks_list', label: 'tracks_list' }, { tool: 'markers_list', label: 'markers_list' }]);
    }
    renderBody();
  } });
})();
