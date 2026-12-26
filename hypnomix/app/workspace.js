// The workspace: the first page of the app without HypnoDAW (served at /workspace.js). The chat at full height, the Listening
// Zone beside it, a divider between them, the calm top bar and the player bar. The chat itself is workchat.js, the guided setup
// onboarding.js, the Listening Zone listening.js. With HypnoDAW nothing here runs. Uses the page's $, esc, get, post, LS, S, go.
var WS = (() => {
  if (typeof DAW_MODE === 'undefined' || DAW_MODE) return null;
  const root = document.documentElement;
  root.classList.add('ws');
  window.HX = window.HX || {};
  window.HX_TOKEN = TOKEN;
  if (!HX.api) HX.api = {get, post, inApp: true};      // what the chat's own scripts ask the app with

  const was = LS.get('hx.ws', {});
  const P = {
    mode: was.mode === 'advanced' ? 'advanced' : 'beginner',            // Beginner the first time
    layout: was.layout === 'chat' ? 'chat' : 'split',
    split: Number(was.split) >= 30 && Number(was.split) <= 75 ? Number(was.split) : 60,
    ctx: was.ctx !== false,
  };
  const save = () => LS.set('hx.ws', P);
  const narrowQ = window.matchMedia ? window.matchMedia('(max-width:1099px)') : null;
  const narrow = () => !!(narrowQ && narrowQ.matches);
  let chat = null, view = '', listenState = 'loading', mountedAs = '';

  // ---------------------------------------------------------------- the page's parts
  const mk = (tag, id, html) => { const e = document.createElement(tag); if (id) e.id = id; if (html) e.innerHTML = html; return e; };
  const main = document.getElementById('main'), header = document.querySelector('header'), nav = header.querySelector('nav');
  const box = mk('section', 'ws', `
    <div id="ws-tools">
      <button type="button" id="ws-ai" class="ws-ai" aria-haspopup="dialog" aria-expanded="false" title="Your AI: change it, or run the guided setup"><i class="ws-dot" aria-hidden="true"></i><span id="ws-ai-t">Your AI</span></button>
      <button type="button" id="ws-new" class="ws-b quiet" title="Start a new conversation. The one you have now is kept in the history.">New chat</button>
      <span class="ws-gap"></span>
      <div class="ws-seg" role="group" aria-label="What the page shows">
        <button type="button" data-ws-lay="split">Both</button><button type="button" data-ws-lay="chat"><span class="ws-long">Chat only</span><span class="ws-short">Chat</span></button><button type="button" data-ws-lay="listening"><span class="ws-long">Listening only</span><span class="ws-short">Listening</span></button>
      </div>
    </div>
    <div id="ws-panes">
      <section id="ws-chat" aria-label="Chat"><p class="ws-quiet">Opening the chat…</p></section>
      <div id="ws-div" role="separator" tabindex="0" aria-orientation="vertical" aria-label="Width of the chat" aria-controls="ws-chat" aria-valuemin="30" aria-valuemax="75" title="Drag to resize. Double-click for the usual width."></div>
      <section id="ws-listen" aria-label="Listening Zone"><div id="ws-lz"></div></section>
    </div>`);
  box.setAttribute('aria-label', 'Workspace'); box.hidden = true;
  main.before(box);
  const bar = mk('div', 'ws-bar'); bar.setAttribute('role', 'region'); bar.setAttribute('aria-label', 'Player'); bar.hidden = true;
  main.after(bar);
  const panes = $('#ws-panes'), div = $('#ws-div'), lz = $('#ws-lz');

  // ---------------------------------------------------------------- the top bar
  const tab = v => nav.querySelector(`button.tab[data-view="${v}"]`);
  const tChat = tab('chat'); tChat.textContent = 'Workspace'; tChat.title = 'The chat and your remixes, side by side';
  const tListen = mk('button'); tListen.className = 'tab'; tListen.dataset.view = 'listening'; tListen.textContent = 'Listening'; tListen.title = 'Only the Listening Zone: play, rate and note your versions';
  nav.prepend(tChat, tListen, tab('home'), document.getElementById('jobtab'));
  const second = ['store', 'create', 'live', 'tools', 'teach', 'wiki', 'prefs'].map(tab).concat(nav.querySelector('button.tab[data-setup]')).filter(Boolean);
  const modeBox = mk('div', 'ws-mode', '<button type="button" data-ws-mode="beginner">Beginner</button><button type="button" data-ws-mode="advanced">Advanced</button>');
  modeBox.className = 'ws-seg'; modeBox.setAttribute('role', 'group'); modeBox.setAttribute('aria-label', 'How much the page shows');
  const more = mk('div', 'ws-morebox', `<button type="button" id="ws-more" class="tab" aria-expanded="false" aria-controls="ws-menu">More<span aria-hidden="true"> ▾</span></button>
    <div id="ws-menu" hidden><div id="ws-menu-mode"></div><div id="ws-menu-tabs"></div><button type="button" id="ws-can" class="tab">What HypnoMix can do</button><div id="ws-menu-rest"></div></div>`);
  header.append(modeBox, more);
  const menu = $('#ws-menu'), moreBtn = $('#ws-more'), menuTabs = $('#ws-menu-tabs'), menuRest = $('#ws-menu-rest');
  // What other scripts put into the bar (the version, free disk space, Report a problem, Theme) goes into More, whenever it comes.
  function gather() {
    [...header.children].forEach(e => { if (!e.matches('.brand, nav, #ws-mode, #ws-morebox')) menuRest.append(e); });
  }
  gather();
  if (window.MutationObserver) new MutationObserver(gather).observe(header, {childList: true});

  // One row, always: what does not fit goes into More, the least used first.
  function fit() {
    const wide = P.mode === 'advanced';
    second.forEach(b => (wide ? nav : menuTabs).append(b));
    if (modeBox.parentNode !== header) more.before(modeBox);
    const over = () => header.scrollWidth > header.clientWidth + 1 || nav.scrollWidth > nav.clientWidth + 1;
    if (wide) for (let i = second.length - 1; i >= 0 && over(); i--) menuTabs.prepend(second[i]);
    if (over()) $('#ws-menu-mode').append(modeBox);
    markMore();
  }
  function markMore() {
    const on = menuTabs.querySelector('button.tab.on');
    moreBtn.classList.toggle('on', !!on);
  }
  let fitting = 0;
  const refit = () => { if (!fitting) fitting = requestAnimationFrame(() => { fitting = 0; fit(); layout(); }); };
  window.addEventListener('resize', refit);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(refit).catch(() => {});
  if (window.MutationObserver) new MutationObserver(refit).observe(nav, {attributes: true, attributeFilter: ['hidden'], subtree: true});      // Activity and Studio come and go

  function openMenu(on, back) {
    if (menu.hidden === !on) return;
    menu.hidden = !on; moreBtn.setAttribute('aria-expanded', String(on));
    if (on) { const f = menu.querySelector('button:not([hidden])'); if (f) f.focus(); } else if (back) moreBtn.focus();
  }
  moreBtn.addEventListener('click', () => openMenu(menu.hidden));
  $('#ws-can').hidden = !window.openWhatItCanDo;      // the list in setup.js
  $('#ws-can').addEventListener('click', () => { openMenu(false, true); window.openWhatItCanDo(); });      // closed first: the list gives the focus back to More
  menu.addEventListener('click', e => { if (e.target.closest('button.tab, #rpbtn')) openMenu(false); });
  document.addEventListener('click', e => {      // a click elsewhere closes it, but not one in a small window opened from it
    if (!menu.hidden && !e.target.closest('#ws-morebox, .theme-pop, #dcpop, #updpop') && document.contains(e.target)) openMenu(false);
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !menu.hidden && !document.querySelector('.theme-pop:not([hidden]), #dcpop, #updpop')) { e.stopPropagation(); openMenu(false, true); }
  });
  more.addEventListener('focusout', e => { if (!menu.hidden && e.relatedTarget && !more.contains(e.relatedTarget) && !e.relatedTarget.closest('.theme-pop, #dcpop, #updpop')) openMenu(false); });

  function setMode(m) {
    P.mode = m === 'advanced' ? 'advanced' : 'beginner'; save();
    drawMode(); fit(); mountListening();
    if (chat) chat.setMode(P.mode);
  }
  function drawMode() {
    root.dataset.wsMode = P.mode;
    modeBox.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.wsMode === P.mode)));
  }
  modeBox.addEventListener('click', e => { const b = e.target.closest('[data-ws-mode]'); if (b && b.dataset.wsMode !== P.mode) { const f = document.activeElement === b; setMode(b.dataset.wsMode); if (f) b.focus(); } });

  // ---------------------------------------------------------------- chat, listening, or both
  const shows = () => (view === 'listening' ? 'listening' : narrow() ? 'chat' : P.layout);
  function layout() {
    const s = shows();
    box.dataset.shows = s;
    box.classList.toggle('narrow', narrow());
    $('#ws-chat').hidden = s === 'listening'; $('#ws-listen').hidden = s === 'chat'; div.hidden = s !== 'split';
    box.querySelectorAll('[data-ws-lay]').forEach(b => {
      b.hidden = b.dataset.wsLay === 'split' && narrow();
      b.setAttribute('aria-pressed', String(b.dataset.wsLay === s));
    });
    if (s === 'split') setSplit(P.split);
    if (view) mountListening();
  }
  function setSplit(pct) {
    const w = panes.clientWidth || 1200, lo = Math.max(30, 100 * 420 / w), hi = Math.min(75, 100 - 100 * 350 / w);
    P.split = Math.round(Math.min(Math.max(pct, Math.min(lo, hi)), hi) * 10) / 10;
    panes.style.setProperty('--ws-split', P.split + '%');
    div.setAttribute('aria-valuenow', String(Math.round(P.split)));
    div.setAttribute('aria-valuetext', `Chat ${Math.round(P.split)} percent, listening ${100 - Math.round(P.split)} percent`);
  }
  div.addEventListener('keydown', e => {
    const step = e.shiftKey ? 10 : 2, to = {ArrowLeft: P.split - step, ArrowRight: P.split + step, Home: 30, End: 75, Enter: 60}[e.key];
    if (to == null) return;
    e.preventDefault(); setSplit(to); save();
  });
  div.addEventListener('dblclick', () => { setSplit(60); save(); });
  div.addEventListener('pointerdown', e => {
    if (e.button) return;
    e.preventDefault(); div.focus(); div.classList.add('drag');
    try { div.setPointerCapture(e.pointerId); } catch (_) {}
    const move = ev => { const r = panes.getBoundingClientRect(); setSplit(100 * (ev.clientX - r.left) / r.width); };
    const up = () => { div.removeEventListener('pointermove', move); div.classList.remove('drag'); save(); };
    div.addEventListener('pointermove', move);
    div.addEventListener('pointerup', up, {once: true}); div.addEventListener('pointercancel', up, {once: true});
  });
  function setLayout(to) {
    if (to === 'listening') { if (view !== 'listening') go('listening'); return; }
    if (!narrow()) { P.layout = to; save(); }
    if (view !== 'chat') go('chat'); else layout();
  }
  box.addEventListener('click', e => { const b = e.target.closest('[data-ws-lay]'); if (b) setLayout(b.dataset.wsLay); });

  // Called by the page's render(): true when this view is the workspace's.
  function show(v) {
    const mine = v === 'chat' || v === 'listening';
    if (mine && v !== view) { view = v; }
    if (!mine) view = '';
    document.body.classList.toggle('ws-on', mine);
    if (mine && !main.hidden) main.innerHTML = '';      // a player of the view before it stops with its view
    box.hidden = !mine; main.hidden = mine;
    document.querySelectorAll('button.tab[data-view]').forEach(b => {
      const on = b.dataset.view === v || (v === 'review' && b.dataset.view === 'home');
      b.classList.toggle('on', on); if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
    openMenu(false); markMore(); drawBar();
    if (mine) { layout(); if (chat) chat.shown(shows() !== 'listening'); } else if (chat) chat.shown(false);
    return mine;
  }

  // ---------------------------------------------------------------- the Listening Zone (listening.js, built on its own)
  const LZ = () => (window.Listening && typeof window.Listening.mount === 'function' ? window.Listening : null);
  function mountListening() {
    const L = LZ();
    if (!L) {
      if (mountedAs !== listenState) {
        mountedAs = listenState;
        lz.innerHTML = listenState === 'loading' ? '<p class="ws-quiet">Opening the Listening Zone…</p>'
          : '<div class="ws-empty"><h2>Listening Zone</h2><p>It could not be opened here. The chat and your songs work as usual.</p></div>';
      }
      return;
    }
    const compact = shows() === 'split' || narrow(), as = P.mode + (compact ? ' compact' : '');
    if (mountedAs === as || shows() === 'chat') return;
    if (/^(loading|missing)?$/.test(mountedAs)) lz.innerHTML = '';
    mountedAs = as;
    try { L.mount(lz, {advanced: P.mode === 'advanced', compact}); } catch (e) { lz.innerHTML = '<p class="ws-quiet">The Listening Zone did not open: ' + esc(e.message) + '</p>'; }
  }
  const now = () => { const L = LZ(); try { return (L && typeof L.now === 'function' && L.now()) || null; } catch (_) { return null; } };
  function drawBar() {      // in the workspace always, on the other pages while something is chosen
    bar.hidden = !(listenState === 'ready' && (view || now()));
    document.body.classList.toggle('ws-hasbar', !bar.hidden);
  }
  function listeningReady() {
    const L = LZ(); listenState = L ? 'ready' : 'missing';
    if (L && typeof L.mountBar === 'function') { try { L.mountBar(bar); } catch (_) { listenState = 'missing'; } }
    drawBar(); if (view) mountListening();
    if (chat) chat.nowChanged();
  }
  document.addEventListener('listening:now', () => { drawBar(); if (chat) chat.nowChanged(); });
  document.addEventListener('listening:jobs', () => { if (chat) chat.redraw(); });
  document.addEventListener('listening:show', () => { if (!view || shows() === 'chat') go('listening'); });      // the song's name in the player bar

  function load(src, done) {
    const s = document.createElement('script'); s.src = src; s.async = false;
    s.onload = () => done && done(true); s.onerror = () => done && done(false);
    document.head.appendChild(s);
  }
  if (window.Listening) setTimeout(listeningReady, 0); else load('/listening.js', listeningReady);

  // ---------------------------------------------------------------- the chat (workchat.js) and the guide (onboarding.js)
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/daw/css/chat.css';      // the cards' look, shared with the DAW's chat
  document.head.insertBefore(css, document.querySelector('link[href="/workspace.css"]'));
  load('/daw/js/chat_cards.js'); load('/daw/js/chat_core.js');
  load('/workchat.js', ok => { if (!ok || !chat) $('#ws-chat').innerHTML = '<p class="ws-quiet">The chat did not load. Reload the page to try again.</p>'; });
  load('/onboarding.js');

  const skip = document.querySelector('.skiplink');
  if (skip) skip.addEventListener('click', e => {
    if (!view) return;
    e.preventDefault();
    if (shows() !== 'listening' && chat) chat.focus(); else { lz.tabIndex = -1; lz.focus(); }
  });
  const relayout = () => { fit(); layout(); if (chat) chat.shown(!!view && shows() !== 'listening'); };
  if (narrowQ) { if (narrowQ.addEventListener) narrowQ.addEventListener('change', relayout); else narrowQ.addListener(relayout); }
  drawMode(); fit();

  return {
    prefs: P, save, show, setMode, setLayout, now, narrow,
    mode: () => P.mode,
    view: () => view,
    listening: LZ,
    attach(c) { chat = c; chat.mount($('#ws-chat')); chat.setMode(P.mode); chat.shown(!!view && shows() !== 'listening'); },
    chat: () => chat,
    guide: null,
    guiding() { return !!(this.guide && this.guide.active()); },
    sync: full => (chat ? chat.sync(full) : Promise.resolve()),
    redraw() { if (chat) chat.redraw(); },
    dropPaths(paths) { if (chat) chat.drop({files: [], paths: (paths || []).map(barePath).filter(Boolean)}); },
  };
})();
