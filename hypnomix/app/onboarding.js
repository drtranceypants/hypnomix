// The guided setup in the chat (served at /onboarding.js): a fixed script, no AI needed. It looks at what is on this computer,
// connects an AI with one click or a pasted key, asks for the music program, shows the Listening Zone and hands over to the AI in
// the same conversation. Every step can be skipped. What was chosen is remembered over a reload; a key never is: it goes from
// its field to the app's own settings and nowhere else. The workspace (workspace.js) and its chat (workchat.js) carry it.
(() => {
  if (typeof WS === 'undefined' || !WS || !WS.chat || !WS.chat()) return;
  const KEY = 'hx.ws.guide', chat = WS.chat();
  const G = Object.assign({on: false, step: '', part: '', log: [], after: '', conv: '', ai: '', mode: '', daw: '', done: false}, LS.get(KEY, {}));
  if (!Array.isArray(G.log)) G.log = [];
  const T = {found: null, setup: null, busy: '', err: '', models: [], plugins: false};      // only while the page is open
  const save = () => LS.set(KEY, G);
  const host = () => chat.guideHost();
  const says = (...t) => G.log.push({t: t.join('\n')});
  const mine = t => G.log.push({me: 1, t});
  const canDo = () => (Array.isArray(window.WHAT_IT_CAN_DO) ? window.WHAT_IT_CAN_DO : []);      // one list for the whole app: setup.js
  const greet = () => { says(WELCOME); if (canDo().length) G.log.push({can: 1}); says(foundText()); };

  const KEYS = {
    gemini: {name: 'Google Gemini', why: 'The free way: a Google account is enough, no card. It has daily limits, and Google may use what you send on the free tier.'},
    anthropic: {name: 'Claude', why: 'A key from Anthropic. You pay for what you use.'},
    openai: {name: 'OpenAI', why: 'A key from OpenAI. You pay for what you use.'},
    openrouter: {name: 'OpenRouter', why: 'One key for models of many companies. You pay for what you use.'},
  };
  const DAW = {live: 'Ableton Live', reaper: 'REAPER', logic: 'Logic', none: 'No music program'};
  const WELCOME = 'Welcome to HypnoMix! I help you with your songs, beside the music program you already use. You play and decide. This is what we can do together:';
  const SITE = {claude: 'https://claude.com/product/claude-code', codex: 'https://developers.openai.com/codex/cli', gemini: 'https://geminicli.com'};      // where each program is explained by its maker
  const cliName = id => ((T.found && T.found.clis || []).find(c => c.id === id) || {}).name || id;

  // ---------------------------------------------------------------- what is there
  async function look() {
    const [f, s] = await Promise.all([get('/api/setup/found', 20000).catch(() => null), T.setup ? T.setup : get('/api/setup/state', 20000).catch(() => null)]);
    const o = v => (v && typeof v === 'object' ? v : {}), a = v => (Array.isArray(v) ? v : []);
    T.found = {clis: a(o(f).clis), ollama: Object.assign({found: false, running: false, models: []}, o(o(f).ollama)), keys: a(o(f).keys), daws: o(o(f).daws)};
    T.setup = o(s);
  }
  function foundText() {
    const f = T.found, xs = f.clis.filter(c => c.available).map(c => c.name);
    if (f.ollama.running && f.ollama.models.length) xs.push('Ollama with ' + f.ollama.models.length + ' model' + (f.ollama.models.length === 1 ? '' : 's'));
    else if (f.ollama.found) xs.push('Ollama');
    f.keys.forEach(k => xs.push('a saved key for ' + ((KEYS[k.id] || {}).name || k.label)));
    ['live', 'reaper', 'logic'].forEach(d => { if (f.daws[d]) xs.push(DAW[d]); });
    return xs.length ? 'I had a look at this computer and found ' + (xs.length > 1 ? xs.slice(0, -1).join(', ') + ' and ' + xs[xs.length - 1] : xs[0]) + '.' : 'I had a look at this computer. There is no AI program on it yet, and that is fine.';
  }

  // ---------------------------------------------------------------- the steps: each one is a card with buttons
  const opt = (go, title, why, rec) => `<button type="button" class="wg-opt${rec ? ' rec' : ''}" data-wg="${esc(go)}"><b>${esc(title)}</b>${rec ? '<span class="wg-rec">recommended</span>' : ''}${why ? `<small>${esc(why)}</small>` : ''}</button>`;
  const btn = (go, title, cls) => `<button type="button" class="ws-b ${cls || ''}" data-wg="${esc(go)}">${esc(title)}</button>`;
  const steps = () => (G.part === 'ai' ? ['ai'] : ['ai', 'daw'].concat(WS.listening() ? ['listen'] : []));
  const nth = s => { const xs = steps(), i = xs.indexOf(s); return xs.length > 1 && i >= 0 ? `<div class="wg-step">Step ${i + 1} of ${xs.length}</div>` : ''; };
  const card = (step, title, body, row) => `<div class="wg-card" role="group" aria-labelledby="wg-t" tabindex="-1">${nth(step)}<h3 id="wg-t">${esc(title)}</h3>${body}
    <div class="wg-err" role="alert" ${T.err ? '' : 'hidden'}>${esc(T.err)}</div><div class="wg-row">${T.busy ? `<span class="ws-spin" aria-hidden="true"></span><span>${esc(T.busy)}</span>` : row}</div></div>`;
  const SKIP = btn('skip', 'Skip this step', 'quiet'), CAN_BTN = () => (window.openWhatItCanDo ? btn('can', 'What HypnoMix can do') : '');

  const CARD = {
    welcome: () => card('', 'Shall we set things up?', '<p>It takes about two minutes, needs no AI and costs nothing. You can skip every step and come back later.</p>',
      btn('begin', 'Start', 'primary') + btn('never', 'Not now', 'quiet')),
    ai() {
      const f = T.found, now = chat.ai(), xs = [];
      if (now.ready) xs.push(['keep', `Keep ${now.name}`, 'It is connected and ready.']);
      f.clis.filter(c => c.available).forEach(c => { if (!(now.ready && now.id === 'cli' && now.name === c.name)) xs.push(['cli:' + c.id, `Use ${c.name}`, 'It is installed here. Your own subscription is used, no key needed.']); });
      f.keys.forEach(k => { if (!(now.ready && now.id === k.id)) xs.push(['saved:' + k.id, `Use your saved ${(KEYS[k.id] || {}).name || k.label} key`, 'It is checked first.']); });
      if (f.ollama.running && f.ollama.models.length && !(now.ready && now.id === 'ollama')) xs.push(['ollama', 'Use Ollama on this computer', 'Free and private, nothing goes online. Slower, and best with 16 GB of memory.']);
      xs.push(['keys', 'Paste a key', 'From Google (there is a free way), Anthropic, OpenAI or OpenRouter.']);
      if (!f.clis.some(c => c.available)) xs.push(['subs', 'I pay for Claude, ChatGPT or Gemini', 'Use that subscription, without a key.']);
      if (!(f.ollama.running && f.ollama.models.length)) xs.push(['local', 'Run an AI on this computer', 'Free and private with Ollama. A few GB to download.']);
      return card('ai', 'Which AI should I use?', '<p>It answers you here, runs the checks and explains what they found. Anything that changes your song waits for your OK.</p>'
        + `<div class="wg-opts">${xs.map((x, i) => opt(x[0], x[1], x[2], !i)).join('')}</div>`, SKIP);
    },
    keys: () => card('ai', 'Where is your key from?', `<div class="wg-opts">${Object.keys(KEYS).map((k, i) => opt('key:' + k, KEYS[k].name, KEYS[k].why, !i)).join('')}</div>`, btn('to:ai', 'Back') + SKIP),
    key() {
      const id = KEYS[G.key] ? G.key : 'gemini', g = ((T.setup || {}).providers || {})[id] || {};
      const list = (Array.isArray(g.steps) ? g.steps : []).map(s => (/desktop AI app/.test(s) ? 'A Claude subscription does not include keys. To use the subscription, go back and choose it there.' : s));
      return card('ai', `Your ${KEYS[id].name} key`, `${list.length ? `<ol>${list.map(s => `<li>${esc(s)}</li>`).join('')}</ol>` : ''}
        ${/^https:\/\//.test(g.url || '') ? `<p><a href="${esc(g.url)}" target="_blank" rel="noopener noreferrer">Open the page with the keys</a></p>` : ''}
        <div class="wg-key"><label class="sr" for="wg-key">${esc(KEYS[id].name)} key</label><input type="password" id="wg-key" placeholder="Paste your key here" autocomplete="off" autocapitalize="off" spellcheck="false" ${T.busy ? 'disabled' : ''}>
        <button type="button" class="ws-b primary" data-wg="check" ${T.busy ? 'disabled' : ''}>Check and connect</button></div>
        <p class="ws-dim">It stays on this computer and is sent only to ${esc(KEYS[id].name)}. It never becomes part of this conversation.</p>`, btn('to:keys', 'Back') + SKIP);
    },
    model() {
      const xs = T.models;
      return card('ai', 'Which model?', `<p>The key works. Choose the model that answers you.</p><div class="wg-key"><label class="sr" for="wg-model">Model</label>
        <select id="wg-model">${xs.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('')}</select><button type="button" class="ws-b primary" data-wg="model">Use it</button></div>`, btn('to:ai', 'Back') + SKIP);
    },
    subs() {
      const xs = T.found.clis.filter(c => SITE[c.id]), one = (id, n) => `<a href="${esc(SITE[id])}" target="_blank" rel="noopener noreferrer">${esc(n)}</a>`;
      return card('ai', 'Use your subscription', `<p>Your subscription comes with a program you install once. HypnoMix then talks to it.</p>
        <ol><li>Install the program of your subscription: ${(xs.length ? xs.map(c => one(c.id, c.name)) : [one('claude', 'Claude Code'), one('codex', 'Codex'), one('gemini', 'Gemini CLI')]).join(', ')}. The link opens its maker's page, which shows how.</li>
        <li>Open Terminal (on Windows: PowerShell), start it once and sign in${xs.length ? ': ' + xs.map(c => `<code>${esc(c.login || c.id)}</code>`).join(', ') : ''}.</li><li>Come back and press Look again.</li></ol>`,
      btn('again', 'Look again', 'primary') + btn('to:ai', 'Back') + SKIP);
    },
    local: () => card('ai', 'An AI on this computer', `<ol><li>Get Ollama from <a href="https://ollama.com/download" target="_blank" rel="noopener noreferrer">ollama.com/download</a> and open it.</li>
        <li>In Terminal (on Windows: PowerShell) get a model: <code>ollama pull gpt-oss:20b</code> (about 14 GB, for 16 GB of memory) or <code>ollama pull qwen3:8b</code> (smaller, for 8 GB).</li>
        <li>In Ollama's settings, set the context length to 64k, so it can read long reports.</li><li>Leave Ollama running, come back and press Look again.</li></ol>`,
      btn('again', 'Look again', 'primary') + btn('to:ai', 'Back') + SKIP),
    daw() {
      const d = T.found.daws, xs = [];
      if (d.live) xs.push(['daw:live', 'Ableton Live', 'I can read your set and make changes in it, after your OK.']);
      if (d.reaper) xs.push(['daw:reaper', 'REAPER', 'I can read your project and make changes in it, after your OK.']);
      if (d.logic) xs.push(['daw:logic', 'Logic', 'You export your tracks and drop them here.']);
      xs.push(['daw:none', "I'll drop files here", 'Any mix or folder of tracks. Works with every music program.']);
      if (!d.live) xs.push(['daw:live', 'Ableton Live', 'I did not find it on this computer.']);
      if (!d.reaper) xs.push(['daw:reaper', 'REAPER', 'I did not find it on this computer.']);
      return card('daw', 'Where do you make your music?', `<div class="wg-opts">${xs.map((x, i) => opt(x[0], x[1], x[2], !i)).join('')}</div>`, SKIP);
    },
    live() {
      const ok = T.liveOk || T.found.daws.live_ready;
      return ok ? card('daw', 'Now switch it on in Live', `<ol><li>Restart Ableton Live.</li><li>Open Settings, then <b>Link, Tempo &amp; MIDI</b>.</li><li>Under <b>Control Surface</b>, choose <b>AbletonOSC</b>.</li></ol><p class="ws-dim">You can do this later. The page under More, Live shows whether it answers.</p>`, btn('dawdone', 'Done', 'primary') + btn('to:daw', 'Back') + SKIP)
        : card('daw', 'Connect Ableton Live', '<p>I put a small helper into the folder where Live looks for remote controls. None of your sets is touched.</p>', btn('liveinstall', 'Add the helper', 'primary') + btn('to:daw', 'Back') + SKIP);
    },
    reaper: () => card('daw', 'Connect REAPER', '<p>I start a small helper inside REAPER, and open REAPER if it is closed. Nothing is installed, and it stops when REAPER quits.</p>',
      btn('reaperstart', 'Connect REAPER', 'primary') + btn('to:daw', 'Back') + SKIP),
    listen: () => card('listen', 'This is the Listening Zone', `<p>${esc(WS.narrow() ? 'Tap Listening above the chat to open it.' : 'You see it next to this chat.')} Every version of your songs ends up there.</p>
        <ul><li>Play a version, and jump to another one at the same spot.</li><li>Give it stars, and leave a note at the second you mean.</li><li>Press Send to fix, and the note becomes a job.</li></ul>`,
      btn('listened', 'Got it', 'primary') + btn('song', 'Add a song now') + SKIP),
    end() {
      const a = chat.ai();
      return card('', a.ready ? 'All set' : 'All set, without an AI for now', `<p>${a.ready ? `From here on you talk to ${esc(a.name)}. Ask anything, or start with one of these.` : 'Scans, fixes, mixing, mastering and the Listening Zone work without one. Connect one whenever you like, with the button at the top left.'}</p>`,
        a.ready ? btn('hello', `Say hello to ${a.name}`, 'primary') + CAN_BTN() + (T.plugins ? btn('plugins', 'Add the HypnoMix plug-ins') : '') + btn('close', 'Close the guide', 'quiet')
          : btn('close', 'Finish', 'primary') + CAN_BTN() + btn('to:ai', 'Connect an AI') + (T.plugins ? btn('plugins', 'Add the HypnoMix plug-ins') : ''));
    },
  };

  // ---------------------------------------------------------------- drawing
  const bubble = m => (m.can ? `<ul class="wg-can">${canDo().map(x => `<li><b>${esc(x.title)}</b> <span>${esc(x.what)}</span></li>`).join('')}</ul>` : m.me ? `<div class="ws-me wg-me">${esc(m.t)}</div>` : `<div class="wg-app">${String(m.t).split('\n').map(p => `<p>${esc(p)}</p>`).join('')}</div>`);
  const stale = () => !!(G.conv && chat.store.id && G.conv !== chat.store.id);
  function draw() {
    const h = host(); if (!h) return;
    if (G.done && !G.on && stale()) { G.log = []; G.done = false; save(); }      // a new conversation begins without the old guide
    const on = G.on || (G.done && G.log.length > 0), was = h.dataset.on;
    h.hidden = !on; h.dataset.on = on ? '1' : '';
    if (!on) { h.innerHTML = ''; h._h = ''; if (was) chat.later([]); return; }
    const html = !G.on ? `<details class="wg-done"><summary>Guided setup: finished</summary>${G.log.map(bubble).join('')}</details>`
      : G.log.map(bubble).join('') + (T.found && CARD[G.step] ? CARD[G.step]() : `<div class="wg-row"><span class="ws-spin" aria-hidden="true"></span><span>Looking at what is on this computer…</span></div>`);
    if (h._h !== html) {
      const k = $('#wg-key'), typed = k && h._s === G.step + G.key ? k.value : '', focused = k && document.activeElement === k;      // a key being typed stays in its field, and only there
      h._h = html; h._s = G.step + G.key; h.innerHTML = html;
      const n = $('#wg-key'); if (n && typed) { n.value = typed; if (focused && !n.disabled) n.focus(); }
    }
    if (was !== '1') chat.later([]);
  }
  // The step somebody chose: drawn, scrolled to, read out and ready for the keyboard.
  function show() {
    save(); draw();
    const c = host().querySelector('.wg-card'); if (!c) { chat.toLatest(); return; }
    const f = c.querySelector('#wg-key:not(:disabled), select, .wg-opt, .ws-b.primary') || c;
    f.focus({preventScroll: true}); chat.reveal(G.step === 'welcome' ? host() : c);
  }
  function to(step) {
    G.step = step; T.err = '';
    const last = chat.store.items[chat.store.items.length - 1]; G.after = last ? last.id : '';
    show();
  }
  function next(from) {
    const xs = steps(), i = xs.indexOf(from);
    if (i + 1 < xs.length) { if (xs[i + 1] === 'listen' && !WS.narrow() && WS.prefs.layout === 'chat') WS.setLayout('split'); to(xs[i + 1]); } else finish();
  }
  async function finish() {
    try { T.plugins = !!(await get('/api/setup/plugins', 8000)).prompt_due; } catch (_) { T.plugins = false; }
    remember(); to('end');
  }
  const remember = () => post('/api/setup/finish', Object.assign({done: true}, G.mode ? {mode: G.mode} : {}, G.daw ? {daw: ['live', 'reaper'].includes(G.daw) ? G.daw : 'other'} : {})).catch(() => {});
  function end(keep) {
    G.on = false; G.done = !!keep; G.step = ''; G.conv = chat.store.id || '';
    if (!keep) G.log = [];
    save(); draw(); chat.later([]);
  }

  async function busy(text, fn) {
    if (T.busy) return;
    T.busy = text; T.err = ''; draw();
    try { await fn(); T.busy = ''; } catch (e) { T.busy = ''; T.err = String((e && e.message) || e); draw(); const x = host().querySelector('.wg-err'); if (x) x.scrollIntoView({block: 'nearest'}); const k = $('#wg-key'); if (k) k.focus(); }
  }
  async function connect(body, mode, name) {
    const r = await post('/api/setup/connect', body);
    if (r && r.settings) chat.store.settings = r.settings;
    G.mode = mode; G.ai = name;
    const p = ((r && r.settings && r.settings.providers) || []).find(x => x.id === body.provider);
    if (p && !p.model && r.models && r.models.length) { T.models = r.models.filter(m => typeof m === 'string'); T.busy = ''; to('model'); return; }
    T.busy = ''; connected();
  }
  function connected() {
    const a = chat.ai();
    says(`${a.name || G.ai} is connected${a.model ? ', with the model ' + a.model : ''}.` + (a.id === 'cli' ? ' If it asks you to sign in, start it once in Terminal.' : ''));
    chat.later([]); next('ai');
  }

  // ---------------------------------------------------------------- the buttons
  async function act(a) {
    const [what, arg] = a.split(':');
    if (T.busy) return;
    if (what === 'to') to(arg);
    else if (what === 'begin') { mine('Start'); to('ai'); }
    else if (what === 'never') { remember(); end(false); chat.focus(); }
    else if (what === 'skip') { mine('Skip this step'); next(G.step === 'listen' ? 'listen' : ['daw', 'live', 'reaper'].includes(G.step) ? 'daw' : 'ai'); }
    else if (what === 'keep') { const n = chat.ai(); mine('Keep ' + n.name); G.mode = n.id === 'cli' ? 'cli' : n.id === 'ollama' ? 'local' : 'key'; next('ai'); }
    else if (what === 'cli') await busy(`Connecting ${cliName(arg)}…`, async () => { const n = cliName(arg); await connect({provider: 'cli', model: arg}, 'cli', n); });
    else if (what === 'saved') await busy('Checking the key…', () => connect({provider: arg}, 'key', (KEYS[arg] || {}).name || arg));
    else if (what === 'ollama') await busy('Connecting Ollama…', () => {
      const xs = T.found.ollama.models, st = chat.store.settings, was = ((st && st.providers || []).find(p => p.id === 'ollama') || {}).model;
      return connect({provider: 'ollama', model: xs.includes(was) ? was : xs[0]}, 'local', 'Ollama');
    });
    else if (what === 'keys' || what === 'subs' || what === 'local') to(what);
    else if (what === 'key') { G.key = arg; to('key'); }
    else if (what === 'check') {
      const k = $('#wg-key'), v = k ? k.value.trim() : '';
      if (!v) { T.err = 'Paste the key into the field first.'; draw(); const n = $('#wg-key'); if (n) n.focus(); return; }
      const g = ((T.setup || {}).providers || {})[G.key] || {};
      await busy('Checking the key…', () => connect(Object.assign({provider: G.key, key: v}, g.model ? {model: g.model} : {}), 'key', KEYS[G.key].name));
    }
    else if (what === 'model') { const m = ($('#wg-model') || {}).value; await busy('One moment…', async () => { chat.store.settings = await post('/api/chat/settings', {provider: G.key || chat.store.settings.provider, model: m}); T.busy = ''; connected(); }); }
    else if (what === 'again') await busy('Looking again…', async () => {
      const from = G.step; await look(); T.busy = '';
      const f = T.found, ok = from === 'local' ? f.ollama.running && f.ollama.models.length : f.clis.some(c => c.available);
      if (ok) to('ai');
      else { T.err = from === 'local' ? (f.ollama.running ? 'Ollama runs, but it has no model yet: do the second point.' : f.ollama.found ? 'Ollama is here, but it does not answer. Open it, then look again.' : 'Ollama is not here yet.') : 'I did not find one of these programs yet. A new Terminal window may be needed after installing.'; draw(); }
    });
    else if (what === 'daw') {
      G.daw = arg; mine(arg === 'none' ? "I'll drop files here" : DAW[arg]);
      post('/api/setup/daw', {daw: ['live', 'reaper'].includes(arg) ? arg : 'other'}).catch(() => {});
      if (arg === 'live' || arg === 'reaper') { to(arg); return; }
      says(arg === 'none' ? 'Good. Drop a mix, a folder of tracks or a whole set anywhere on this chat.'
        : 'In Logic, choose File, Export, All Tracks as Audio Files. Then drop that folder on this chat.');
      next('daw');
    }
    else if (what === 'liveinstall') await busy('Adding the helper…', async () => { const r = await post('/api/setup/live', {}); T.liveOk = !!(r && r.live && r.live.installed); if (!T.liveOk) throw new Error('The helper could not be added. Open Setup under More to see what went wrong.'); T.busy = ''; to('live'); });
    else if (what === 'reaperstart') await busy('Starting it in REAPER…', async () => { await post('/api/setup/reaper', {}); T.busy = ''; says('REAPER is connected.'); next('daw'); });
    else if (what === 'dawdone') { says('Ableton Live is prepared.'); next('daw'); }
    else if (what === 'listened') { mine('Got it'); next('listen'); }
    else if (what === 'song') { const L = WS.listening(), f = document.getElementById('ws-file'); if (L && L.addSong) L.addSong(); else if (f) f.click(); }
    else if (what === 'can') { if (window.openWhatItCanDo) window.openWhatItCanDo(); }
    else if (what === 'plugins') { if (window.openSetup) window.openSetup('extras'); }
    else if (what === 'hello') { end(true); chat.send('Hello! I just finished the setup. What can you do for me, and what should we start with?', {chip: true}); chat.focus(); }
    else if (what === 'close') { end(true); chat.focus(); }
  }
  host().addEventListener('click', e => { const b = e.target.closest('[data-wg]'); if (b && !b.disabled) act(b.dataset.wg).catch(err => showMsg(err.message, 'hint')); });
  host().addEventListener('keydown', e => { if (e.target.id === 'wg-key' && e.key === 'Enter') { e.preventDefault(); act('check'); } });

  // ---------------------------------------------------------------- starting it
  async function start(part) {      // '' the whole guide, 'ai' only the AI
    if (WS.view() === 'listening' || !WS.view()) go('chat');
    if (G.on && part === 'ai' && ['ai', 'keys', 'key', 'subs', 'local', 'model'].includes(G.step)) { show(); return; }
    if (!(G.on && part === 'ai')) { G.log = []; G.part = part === 'ai' ? 'ai' : ''; G.key = ''; }
    G.on = true; G.done = false; G.step = part === 'ai' ? 'ai' : 'welcome'; T.err = ''; T.busy = '';
    to(G.step);
    await look();
    if (part !== 'ai') greet();
    show();
  }
  async function begin() {
    if (G.on) { draw(); await look(); draw(); chat.reveal(G.step === 'welcome' ? host() : host().querySelector('.wg-card') || host()); return; }
    draw();
    if (chat.ai().ready && chat.store.items.length) return;      // somebody who already works with it
    let s; try { s = await get('/api/setup/state', 20000); } catch (_) { return; }
    T.setup = s;
    if (!s || s.done || G.on) return;
    G.on = true; G.done = false; G.part = ''; G.log = []; G.step = 'welcome'; draw();
    await look();
    greet();
    save(); draw(); chat.reveal(host());
  }
  async function boot() {      // once, when the conversation is there; then teacher.js may open its tab, if the guide is not needed
    try { await begin(); } finally { WS.guide.booted = true; document.dispatchEvent(new Event('ws:guide')); }
  }
  WS.guide = {start, boot, draw, active: () => !!G.on, after: () => G.after};
  if (chat.loaded && chat.loaded()) boot();
})();
