/* HypnoDAW · Review: what hears the song, said as it is.
   A scan measures the tracks on this computer and hears nothing. The Listener is one model the person chooses and that hears
   the loudest part of the bounce, only when they ask for it and only after they saw what is sent (guided_review.py
   ask_listener -> chat.py listen_tool). This file draws the row under Review's bar and the small window that sets the
   Listener up. It names no model that nothing runs, and shows no notes that nobody wrote.
   review.js calls HX.listener.bar({ dir, demo }); guided_review.js reads HX.listener.state(). */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;
  const OFF = { provider: '', options: [] };
  let L = OFF, asked = 0, reading = null, asking = false, barAt = null, ov = null, esc = null;

  const chosen = () => (L.options || []).find((o) => o.id === L.provider) || null;
  const ready = () => { const c = chosen(); return !!c && (!!c.local || !!c.has_key); };
  const state = () => { const c = chosen(); return { configured: ready(), provider: c ? c.id : '', label: c ? c.label : '', model: c ? c.model : '', local: !!(c && c.local) }; };

  function take(settings) {
    const next = settings && settings.listen && Array.isArray(settings.listen.options) ? settings.listen : null;
    if (!next) return;
    const was = JSON.stringify(state());
    L = next;
    if (JSON.stringify(state()) !== was) redrawBar();
  }
  /* asked again each time Review is drawn, at most every few seconds: a key may have been saved on another page */
  function refresh(now) {
    if (!HX.api || !HX.api.inApp || typeof HX.api.get !== 'function') return Promise.resolve();
    if (reading) return reading;
    if (!now && Date.now() - asked < 4000) return Promise.resolve();
    asked = Date.now();
    reading = HX.api.get('/api/chat/state').then((d) => take(d && (d.settings || d))).catch(() => {}).then(() => { reading = null; });
    return reading;
  }
  function redrawBar() {
    if (!barAt || !barAt.el || !barAt.el.isConnected) return;
    const old = barAt.el, next = draw(barAt.ctx);
    old.replaceWith(next);
  }

  /* ── the row ── */
  function draw(ctx) {
    const c = chosen(), on = ready();
    let says, more = '', act = null;
    if (ctx.demo) says = 'The findings here are written examples. Nothing was scanned, and nothing is sent.';
    else if (!c) { says = 'Off. Your audio stays on this computer.'; act = 'Set up a Listener…'; }
    else if (!on) { says = c.label + ' is chosen, but no key is saved for it.'; act = 'Add its key…'; }
    else { says = c.label; more = ' · ' + c.model; says += c.local ? ' · on this computer' : ' · asks before anything is sent'; }
    const el = h('div.rv-listener-bar.rv-listener-dense#rvListenBar', null,
      h('span.rv-lst-part', { 'data-info': 'A scan reads and measures your tracks here: levels, pitch, timing, noise, masking, true peak. It needs no AI and no internet, and it does not hear the song the way a person does.' },
        h('b', null, ctx.demo ? 'Demo' : 'Scan'), ctx.demo ? h('span', null, says) : h('span', null, 'Measured on this computer', h('i.rv-lst-more', null, ', no AI needed'))),
      ctx.demo ? null : h('span.rv-model-sep', { 'aria-hidden': 'true' }),
      ctx.demo ? null : h('span.rv-lst-part#rvListenState', { 'data-info': 'The Listener is an optional AI model that hears the loudest part of your bounce and writes notes by ear. It hears nothing until you ask it to.' },
        h('b', null, 'Listener'), h('span', null, says, more ? h('i.rv-lst-more', null, more) : null)),
      h('div.rv-listener-ctls', null,
        on && !ctx.demo ? h('button.btn#btnAskListener', { type: 'button', disabled: !ctx.dir || asking, onclick: () => ask(ctx.dir), 'data-info': ctx.dir ? 'Shows what would be heard, by whom and what it costs, and waits for your yes. The notes join your findings.' : 'Scan the song first: the Listener hears the bounce the scan makes' }, 'Ask the Listener…') : null,
        act ? h('button.btn.rv-listener-key-warn' + (c ? '' : '.quiet') + '#btnSetupListener', { type: 'button', onclick: setup }, act)
          : h('button.btn.ghost#btnSetupListener', { type: 'button', onclick: setup }, ctx.demo ? 'About the Listener' : 'Change…')));
    barAt = { el, ctx };
    return el;
  }
  function bar(ctx) { refresh(false); return draw(ctx || {}); }

  function ask(dir) {
    if (!dir || asking) return;
    asking = true; redrawBar();
    if (HX.focusAssistant) HX.focusAssistant();              /* the card that asks for the yes is in the chat */
    HX.api.post('/api/review/guided/listen', { dir })
      .then((r) => { if (r && r.line && HX.toast) HX.toast(r.line, 3600); if (HX.chat && HX.chat.sync) HX.chat.sync(false); })
      .catch((e) => { if (HX.toast) HX.toast((e && e.message) || 'The Listener could not be asked.', 4200); })
      .then(() => { asking = false; redrawBar(); });
  }

  /* ── the window that sets it up ── */
  function close() {
    if (esc) { document.removeEventListener('keydown', esc, true); esc = null; }
    if (!ov) return;
    const back = ov._back; ov.remove(); ov = null;
    if (back && back.isConnected && back.focus) back.focus(); else { const b = document.getElementById('btnSetupListener'); if (b) b.focus(); }
  }
  function setup() {
    close();
    ov = h('div.overlay.rv-wiki-ov', { onclick: (e) => { if (e.target === ov) close(); } });
    ov._back = document.activeElement;
    document.body.append(ov);
    esc = (e) => { if (e.key === 'Escape' && ov) { e.stopPropagation(); e.preventDefault(); close(); } };
    document.addEventListener('keydown', esc, true);
    const pick = { id: L.provider, key: '', model: '', msg: '', busy: false };
    const inApp = !!(HX.api && HX.api.inApp);
    const paint = () => {
      if (!ov) return;
      const cur = (L.options || []).find((o) => o.id === pick.id) || null;
      const radio = (id, label, small) => h('label.rv-lst-choice' + (pick.id === id ? '.on' : ''), null,
        h('input', { type: 'radio', name: 'rvListener', checked: pick.id === id, onchange: () => { pick.id = id; pick.key = ''; pick.model = ''; pick.msg = ''; paint(); const r = ov && ov.querySelector('input[name=rvListener]:checked'); if (r) r.focus(); } }),
        h('span', null, h('b', null, label), h('small', null, small)));
      const smallOf = (o) => o.local ? 'A trial: runs on this computer, but you start the model yourself, and its notes are weaker.'
        : (o.has_key ? 'Key saved. ' : 'Needs your own key from ' + o.keys_at + '. ') + (o.id === 'gemini' ? 'On its free tier Google may use what you send to improve its models.' : '');
      const keyBox = cur && !cur.local ? h('label.rv-lst-field', null, h('span', null, cur.label + ' key' + (cur.key_hint ? ' (saved: ' + cur.key_hint + ')' : '')),
        h('input#rvListenKey', { type: 'password', autocomplete: 'off', spellcheck: 'false', placeholder: cur.key_hint ? 'Paste a new one to replace it' : 'Paste your key', value: pick.key, oninput: (e) => { pick.key = e.target.value; } })) : null;
      const modelBox = cur && (cur.picks || []).length ? h('label.rv-lst-field', null, h('span', null, 'Model'),
        h('select#rvListenModel', { onchange: (e) => { pick.model = e.target.value; } },
          (cur.picks.some((p) => p.id === cur.model) ? [] : [{ id: cur.model, note: 'your choice' }]).concat(cur.picks)
            .map((p) => h('option', { value: p.id, selected: p.id === (pick.model || cur.model) }, p.id + ': ' + p.note)))) : null;
      ov.replaceChildren(h('div.rv-wiki-box.rv-lst-box', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'The Listener' },
        h('div.rv-wiki-head', null, h('div.rv-wiki-title', null, h('b', null, 'The Listener'), h('span', null, 'Optional: notes by ear, next to what the scan measured')),
          h('button.btn.ghost', { type: 'button', 'aria-label': 'Close', onclick: close }, '×')),
        h('div.rv-wiki-content', null,
          h('p.rv-wiki-sum', null, 'The scan measures. The Listener is an AI model that hears the loudest part of your bounce, about 45 seconds, and writes down what it notices: balance, clarity, energy. It can be wrong, so take its notes as an opinion.'),
          inApp ? h('div.rv-lst-choices', { role: 'radiogroup', 'aria-label': 'Who listens' }, radio('', 'Off', 'Your audio stays on this computer.'), (L.options || []).map((o) => radio(o.id, o.label, smallOf(o)))) : null,
          inApp ? keyBox : null, inApp ? modelBox : null,
          h('p.rv-wiki-sum', null, 'It hears nothing until you ask. Each time you first see what would be sent, to whom and roughly what it costs: a reduced mono copy with HypnoMix’s measurements, never your separate tracks.'),
          inApp ? h('p.rv-wiki-sum', null, 'The key is kept on this computer and goes only to that service. Your Assistant stays the one you chose.') : h('p.rv-wiki-sum', null, 'You can set it up in the HypnoDAW app.'),
          pick.msg ? h('p.rv-wiki-req', { role: 'status' }, pick.msg) : null),
        h('div.rv-wiki-foot', null,
          h('button.btn.ghost', { type: 'button', style: { marginLeft: 'auto' }, onclick: close }, inApp ? 'Cancel' : 'Close'),
          inApp ? h('button.btn.primary#rvListenSave', { type: 'button', disabled: pick.busy, onclick: save }, pick.busy ? 'Saving…' : 'Save') : null)));
    };
    const save = () => {
      const cur = (L.options || []).find((o) => o.id === pick.id) || null;
      if (cur && !cur.local && !cur.has_key && !pick.key.trim()) { pick.msg = 'Paste your ' + cur.label + ' key first. You get one at ' + cur.keys_at + '.'; paint(); const k = ov.querySelector('#rvListenKey'); if (k) k.focus(); return; }
      const body = { listen_provider: pick.id };
      if (cur) body.listen_model = pick.model || cur.model;
      if (pick.key.trim()) body.listen_key = pick.key.trim();
      pick.busy = true; pick.msg = ''; paint();
      HX.api.post('/api/chat/settings', body).then((s) => {
        take(s); HX.emit('listener', state()); close();
        const now = state();
        if (HX.toast) HX.toast(now.configured ? 'Listener: ' + now.label + '. It hears nothing until you ask.' : 'The Listener is off', 3000);
      }).catch((e) => { pick.busy = false; pick.msg = (e && e.message) || 'That could not be saved.'; paint(); });
    };
    paint();
    const first = ov.querySelector('input[name=rvListener]:checked') || ov.querySelector('button');
    if (first) first.focus();
    if (inApp) refresh(true).then(() => { if (ov && !pick.busy && !pick.key) { pick.id = L.provider; paint(); const r = ov.querySelector('input[name=rvListener]:checked'); if (r) r.focus(); } });
  }

  HX.on('chat-settings', (s) => take(s));
  HX.listener = { state, bar, setup, ask, refresh, close };
})();
