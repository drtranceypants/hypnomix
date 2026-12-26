// The guided setup (hypnomix/app/setup.py): shown the first time the app opens, and from the Setup button.
// Runs in both the standalone app (/) and as a modal overlay inside HypnoDAW (/daw/).
(() => {
const IN_DAW = !!(window.HX && typeof location !== 'undefined' && location.pathname.startsWith('/daw'));
const HAS_DAW = IN_DAW || (typeof DAW_MODE !== 'undefined' && DAW_MODE === true);     // HypnoDAW's own pages, and its app tabs (Songs, Store, …) opened on their own
const CHAT_GUIDE = !IN_DAW && typeof DAW_MODE !== 'undefined' && !DAW_MODE;      // the app without HypnoDAW: its first run is the guide in the chat
const APP_NAME = HAS_DAW ? 'HypnoDAW' : 'HypnoMix';   // the app this setup is opened in
const _$ = s => (typeof $ === 'function' ? $(s) : document.querySelector(s));
const _esc = s => (typeof esc === 'function' ? esc(s) : String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])));
const _tok = () => (typeof TOKEN !== 'undefined' && TOKEN && !/^__/.test(TOKEN) ? TOKEN : (window.HX_TOKEN && !/^__/.test(window.HX_TOKEN) ? window.HX_TOKEN : ''));
const _get = u => (typeof get === 'function' ? get(u) : (window.HX && HX.api && typeof HX.api.get === 'function' ? HX.api.get(u) : fetch(u, {cache:'no-store'}).then(async r => { const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || r.statusText || ('HTTP ' + r.status)); return j; })));
const _post = (u, body) => (typeof post === 'function' ? post(u, body) : (window.HX && HX.api && typeof HX.api.post === 'function' ? HX.api.post(u, body) : fetch(u, {
  method:'POST', headers:{'Content-Type':'application/json','X-Hypnomix':_tok()}, body:JSON.stringify(body || {})
}).then(async r => { const j = await r.json().catch(() => ({})); if (!r.ok) { const e = new Error(j.error || r.statusText); e.fromServer = true; e.data = j; throw e; } return j; })));
const _focusKey = (root) => {
  if (typeof focusKey === 'function') return focusKey(root);
  const a = document.activeElement;
  if (!a || a === document.body || !root || !root.contains(a)) return null;
  if (a.id) return '#' + (typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(a.id) : a.id);
  const at = [...a.attributes].find(x => x.name.startsWith('data-') && x.value !== '');
  return at ? '[' + at.name + '="' + (typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(at.value) : at.value) + '"]' : null;
};
const _restoreFocus = (root, key) => {
  if (typeof restoreFocus === 'function') return restoreFocus(root, key);
  if (!key || !root || (document.activeElement && document.activeElement !== document.body)) return false;
  const el = root.querySelector(key);
  if (el && el.focus) { el.focus({preventScroll: true}); return true; }
  return false;
};

const css = `
@keyframes su-fade{from{opacity:0}to{opacity:1}}
@keyframes su-lift{from{opacity:0;transform:translateY(8px) scale(.99)}to{opacity:1;transform:none}}
#su{position:fixed;inset:0;z-index:560;background:rgba(8,10,14,.72);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px);display:flex;align-items:center;justify-content:center;overflow:hidden;font:400 1rem/1.5 var(--ui,"Inter","SF Pro Text",-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif);-webkit-font-smoothing:antialiased;padding:4vh 12px;scroll-padding-bottom:84px}
#su.su-enter{animation:su-fade 140ms cubic-bezier(.2,.7,.2,1)}
#su.su-enter .box{animation:su-lift 140ms cubic-bezier(.2,.7,.2,1)}
@media (prefers-reduced-motion:reduce){#su.su-enter,#su.su-enter .box{animation:none}}
#su .box{position:relative;background:var(--bg1,var(--card,#161a22));color:var(--tx0,var(--ink,#f2f5fa));width:min(calc(1080px * var(--ui-scale, 1)), 96vw, 56rem);max-height:92vh;border-radius:12px;box-shadow:inset 0 1px 0 rgba(255,255,255,.05),0 20px 60px rgba(0,0,0,.55);display:flex;flex-direction:column;overflow:hidden;padding:0;border:1px solid var(--line2,var(--line,#374357))}
#su .box::before{content:"";position:absolute;left:0;right:0;top:0;height:2px;pointer-events:none;background:linear-gradient(90deg,var(--btn-blue,#3b82f6),var(--acc,var(--accent,#f5a623)),var(--btn-blue-hi,#60a5fa));z-index:2}
#su,#su *{box-sizing:border-box}
#su .su-head{flex:none;display:flex;align-items:flex-start;justify-content:space-between;gap:12px;padding:16px 24px 12px;border-bottom:1px solid var(--line,#283140);background:var(--bg2,var(--card,#1d222c))}
#su .su-close{flex:none;width:28px;height:28px;padding:0;display:inline-flex;align-items:center;justify-content:center;border-radius:7px;font-size:1.15rem;line-height:1;background:transparent;color:var(--tx2,var(--mute,#9ca7b8));border:1px solid var(--line,#283140)}
#su .su-close:hover{background:var(--bg3,#242b38);color:var(--tx0,var(--ink,#f2f5fa));border-color:var(--line2,#374357)}
#su .su-body{flex:1 1 auto;min-height:0;overflow-y:auto;padding:18px 24px 22px;color:var(--tx1,var(--ink,#d2dae6))}
#su h2{margin:0 0 4px;font-size:1.38rem;line-height:1.25;color:var(--tx0,var(--ink,#f2f5fa));letter-spacing:-.01em}#su h2:focus{outline:none}#su .sub{color:var(--tx2,var(--mute,#9ca7b8));margin:0 0 16px;font-size:.94rem}
#su p{margin:0 0 10px}
#su .su-body p,#su .su-body .sub{max-width:76ch}
#su .box:has(.modes),#su .box:has(.can){width:min(calc(1080px * var(--ui-scale, 1)), 96vw)}
#su button{font:inherit;color:var(--tx0,var(--ink,#f2f5fa));background:var(--bg3,#242b38);border:1px solid var(--line2,var(--line,#374357));border-radius:7px;padding:7px 14px;cursor:pointer;transition:background 140ms ease,border-color 140ms ease,box-shadow 140ms ease}
#su button:hover:not(:disabled){background:var(--bg4,#2d3646);border-color:var(--acc,var(--accent,#f5a623));border-color:color-mix(in srgb,var(--acc,var(--accent,#f5a623)) 55%,var(--line2,#374357))}
#su button:disabled{opacity:.45;cursor:default}
#su .steps{display:flex;gap:6px;margin:0;flex-wrap:wrap}#su .steps span{font-size:.76rem;padding:3px 10px;border-radius:99px;border:1px solid var(--line,#283140);background:var(--bg1,var(--bg,#161a22));color:var(--tx2,var(--mute,#9ca7b8));white-space:nowrap}
#su .steps span.on{background:var(--acc,var(--accent,#f5a623));color:var(--acc-ink,var(--accent-ink,#140d02));border-color:var(--acc,var(--accent,#f5a623));font-weight:650}
#su .modes{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,22rem),1fr));gap:14px}
#su .modes .mode:last-child:nth-child(odd){grid-column:1 / -1}
@media (min-width: 1100px){#su .modes{grid-template-columns:repeat(5,minmax(0,1fr))}#su .modes .mode:last-child:nth-child(odd){grid-column:auto}#su .modes .two{grid-template-columns:1fr}}
#su .mode{display:flex;flex-direction:column;justify-content:flex-start;align-items:stretch;text-align:left;border:1.5px solid var(--line,#283140);border-radius:10px;padding:14px 16px;background:var(--bg0,var(--bg,#0f1217));color:var(--tx0,var(--ink,#f2f5fa));cursor:pointer;font:inherit;min-width:0;gap:4px;box-shadow:inset 0 1px 0 rgba(255,255,255,.03)}
#su .mode:hover:not(:disabled){background:var(--bg2,#1d222c);border-color:var(--acc,var(--accent,#f5a623))}#su .mode.sel{background:var(--bg2,#1d222c);border-color:var(--acc,var(--accent,#f5a623));box-shadow:0 0 0 2px var(--acc,var(--accent,#f5a623)) inset}
#su .mode.choice{position:relative;padding-right:28px}#su .mode.choice::after{content:"→";position:absolute;top:14px;right:12px;color:var(--tx2,var(--mute,#9ca7b8));opacity:.45;transition:transform 140ms ease,opacity 140ms ease,color 140ms ease}#su .mode.choice:hover:not(:disabled)::after,#su .mode.choice.sel::after{opacity:1;color:var(--acc,var(--accent,#f5a623));transform:translateX(2px)}
#su .mode b{font-size:1.02rem;line-height:1.3;color:var(--tx0,var(--ink,#f2f5fa))}#su .mode .tag{display:inline-block;align-self:flex-start;margin:2px 0 4px;padding:2px 9px;border:1px solid var(--acc,var(--accent,#f5a623));border:1px solid color-mix(in srgb,var(--acc,var(--accent,#f5a623)) 45%,var(--line,#283140));background:var(--acc-bg,rgba(245,166,35,.16));border-radius:99px;font-size:.72rem;color:var(--acc,var(--accent,#f5a623));font-weight:600;line-height:1.35}
#su .mode p{margin:4px 0;font-size:.88rem;line-height:1.45;color:var(--tx1,var(--ink,#d2dae6))}#su .mode code,#su code{font:.86em var(--mono,"JetBrains Mono","SF Mono",ui-monospace,Menlo,Consolas,monospace);background:var(--bg2,var(--card,#1d222c));color:var(--tx0,var(--ink,#f2f5fa));border:1px solid var(--line,#283140);border-radius:4px;padding:0 4px}
#su .cost{font-size:.82rem;line-height:1.4;color:var(--tx1,var(--ink,#d2dae6));background:var(--bg2,var(--card,#1d222c));border:1px solid var(--line,#283140);border-radius:8px;padding:7px 10px;margin:6px 0}
#su ul{margin:2px 0 0 0;padding-left:16px;font-size:.83rem;line-height:1.4}#su li{margin:3px 0}#su .pro li::marker{content:"+ ";color:var(--ok,#60a5fa)}#su .con li::marker{content:"− ";color:var(--bad,var(--hi,#e2705f))}
#su .two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,11.5rem),1fr));gap:8px 16px;margin-top:2px}
#su .pills{display:flex;gap:6px;flex-wrap:wrap;margin:4px 0 12px}#su .pills button{border:1px solid var(--line2,var(--line,#374357));background:var(--bg3,#242b38);color:var(--tx0,var(--ink,#f2f5fa));border-radius:99px;padding:5px 12px;cursor:pointer;font:inherit;font-size:.88rem}
#su .pills button:hover:not(:disabled){background:var(--bg4,#2d3646);border-color:var(--acc,var(--accent,#f5a623))}
#su .pills button.sel{background:var(--acc,var(--accent,#f5a623));color:var(--acc-ink,var(--accent-ink,#140d02));border-color:var(--acc,var(--accent,#f5a623));font-weight:600}
#su .can{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,17rem),1fr));gap:10px;margin:0 0 14px}
@media (min-width:860px){#su .can{grid-template-columns:repeat(3,minmax(0,1fr))}}
#su .can section{display:flex;flex-direction:column;border:1px solid var(--line,#283140);border-radius:10px;padding:12px 14px;background:var(--bg0,var(--bg,#0f1217))}
#su .can h3{margin:0 0 3px;font-size:1rem;line-height:1.3;color:var(--tx0,var(--ink,#f2f5fa))}#su .can p{margin:0;font-size:.88rem;line-height:1.45}#su .can .pills{margin:auto 0 0;padding-top:9px}
#su ol{padding-left:20px;margin:6px 0 12px}#su ol li{margin:4px 0}
#su label.f{display:block;font-size:.8rem;color:var(--tx2,var(--mute,#9ca7b8));margin:10px 0 3px}
#su input[type=text],#su input[type=password],#su select{width:100%;box-sizing:border-box;padding:9px 11px;border:1px solid var(--line2,var(--line,#374357));border-radius:7px;background:var(--bg0,var(--bg,#0f1217));color:var(--tx0,var(--ink,#f2f5fa));font:inherit;box-shadow:inset 0 1px 2px rgba(0,0,0,.22)}
#su input[type=text]:focus,#su input[type=password]:focus,#su select:focus{outline:none;border-color:var(--acc,var(--accent,#f5a623));box-shadow:inset 0 1px 2px rgba(0,0,0,.22),0 0 0 2px var(--acc-bg,rgba(245,166,35,.16))}
#su .chk{display:flex;gap:8px;align-items:flex-start;margin:10px 0;font-size:.9rem;color:var(--tx1,var(--ink,#d2dae6))}
#su .msg{margin:10px 0;padding:9px 12px;border-radius:8px;font-size:.9rem;border:1px solid var(--line,#283140);background:var(--bg2,#1d222c)}#su .msg.ok{background:rgba(96,165,250,.14);background:color-mix(in srgb,var(--ok,#60a5fa) 14%,transparent);border-color:var(--ok,#60a5fa);border-color:color-mix(in srgb,var(--ok,#60a5fa) 35%,transparent);color:var(--ok,#60a5fa)}#su .msg.bad{background:rgba(226,112,95,.14);background:color-mix(in srgb,var(--bad,var(--hi,#e2705f)) 14%,transparent);border-color:var(--bad,var(--hi,#e2705f));border-color:color-mix(in srgb,var(--bad,var(--hi,#e2705f)) 35%,transparent);color:var(--bad,var(--hi,#e2705f))}
#su code{overflow-wrap:anywhere}#su pre{background:var(--bg0,var(--bg,#0f1217));color:var(--tx0,var(--ink,#f2f5fa));border:1px solid var(--line,#283140);border-radius:8px;padding:8px 10px;white-space:pre-wrap;word-break:break-all;font:400 .82rem/1.45 var(--mono,"JetBrains Mono","SF Mono",ui-monospace,Menlo,Consolas,monospace);margin:6px 0}
#su .nav{flex:none;position:sticky;bottom:0;display:flex;justify-content:space-between;align-items:center;gap:10px;border-top:1px solid var(--line,#283140);padding:12px 24px;background:var(--bg2,var(--card,#1d222c));margin:0}
#su .nav > div{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
#su .nav button,#su .act{border-radius:7px;padding:8px 16px;min-height:0;font:inherit;font-size:.92rem;cursor:pointer}
#su .primary{background:var(--acc,var(--accent,#f5a623));color:var(--acc-ink,var(--accent-ink,#140d02));border:1px solid var(--acc,var(--accent,#f5a623));font-weight:650;box-shadow:inset 0 1px 0 rgba(255,255,255,.22)}
#su .primary:hover:not(:disabled){filter:brightness(1.07)}
#su .ghost{background:transparent;color:var(--tx2,var(--mute,#9ca7b8));border:1px solid var(--line,#283140)!important}
#su .ghost:hover:not(:disabled){background:var(--bg3,#242b38);color:var(--tx0,var(--ink,#f2f5fa));border-color:var(--line2,#374357)!important}
#su .act{background:var(--btn-blue,#3b82f6);color:var(--btn-blue-ink,#ffffff);border:1px solid var(--btn-blue,#3b82f6);font-weight:600;margin-top:4px;box-shadow:inset 0 1px 0 rgba(255,255,255,.18)}
#su .act:hover:not(:disabled){background:var(--btn-blue-hi,#60a5fa);border-color:var(--btn-blue-hi,#60a5fa)}
#su .act:disabled,#su .primary:disabled{opacity:.45;cursor:default}
#su a{color:var(--acc,var(--accent,#f5a623))}#su .small{font-size:.84rem;color:var(--tx2,var(--mute,#9ca7b8))}
#su .bar{height:6px;background:var(--line,#283140);border-radius:4px;margin:6px 0;overflow:hidden}#su .bar i{display:block;height:100%;background:var(--acc,var(--accent,#f5a623))}
#su :focus-visible{outline:2px solid var(--focus,#fbbf24);outline-offset:2px}
#su-banner{position:fixed;right:16px;bottom:42px;z-index:48;width:min(340px,calc(100vw - 24px));max-width:calc(100vw - 24px);box-sizing:border-box;background:var(--bg2,var(--card,#1d222c));color:var(--tx0,var(--ink,#f2f5fa));border:1px solid var(--line2,var(--line,#374357));border-radius:10px;box-shadow:0 12px 32px rgba(0,0,0,.45),inset 0 1px 0 rgba(255,255,255,.05);padding:12px 14px;font:400 .9rem/1.45 var(--ui,"Inter","SF Pro Text",-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif);-webkit-font-smoothing:antialiased;display:flex;flex-direction:column;gap:8px;overflow:hidden}
#su-banner::before{content:"";position:absolute;left:0;right:0;top:0;height:2px;pointer-events:none;background:linear-gradient(90deg,var(--btn-blue,#3b82f6),var(--acc,var(--accent,#f5a623)),var(--btn-blue-hi,#60a5fa))}
#su-banner[hidden]{display:none!important}
#su-banner .su-b-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
#su-banner .su-b-head b{font-size:.95rem;color:var(--tx0,var(--ink,#f2f5fa))}
#su-banner .su-b-x{flex:none;width:24px;height:24px;padding:0;display:inline-flex;align-items:center;justify-content:center;border-radius:6px;background:transparent;color:var(--tx2,var(--mute,#9ca7b8));border:1px solid transparent;cursor:pointer;font:inherit;font-size:1.05rem;line-height:1}
#su-banner .su-b-x:hover{background:var(--bg3,#242b38);color:var(--tx0,var(--ink,#f2f5fa));border-color:var(--line2,#374357)}
#su-banner p{margin:0;font-size:.82rem;color:var(--tx2,var(--mute,#9ca7b8));line-height:1.4}
#su-banner .su-b-acts{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
#su-banner .su-b-acts button{font:inherit;font-size:.82rem;border-radius:7px;padding:5px 12px;cursor:pointer}
#su-banner .su-b-go{background:var(--acc,var(--accent,#f5a623));color:var(--acc-ink,var(--accent-ink,#140d02));border:1px solid var(--acc,var(--accent,#f5a623));font-weight:650}
#su-banner .su-b-go:hover{filter:brightness(1.07)}
#su-banner .su-b-skip{background:transparent;color:var(--tx2,var(--mute,#9ca7b8));border:1px solid var(--line,#283140)}
#su-banner .su-b-skip:hover{background:var(--bg3,#242b38);color:var(--tx0,var(--ink,#f2f5fa))}
#su-banner :focus-visible{outline:2px solid var(--focus,#fbbf24);outline-offset:2px}
@media (max-width: 540px){#su{padding:10px 8px}#su .box{width:100%;max-width:calc(100vw - 16px);max-height:94vh}#su .su-head{padding:12px 14px 10px}#su .su-body{padding:14px}#su .nav{padding:10px 14px;flex-wrap:wrap}#su .modes{grid-template-columns:1fr!important}#su-banner{right:12px;left:12px;width:auto;bottom:48px}}`;
// over HypnoDAW's drawers and HypnoJam (935-1030), under its menus, messages and confirmations (1045 and up)
const LAYER = IN_DAW ? '#su,#su-can,#su-plug{z-index:1040}' : '';
const st = document.createElement('style'); st.textContent = css + css.replace(/#su(?![-\w])/g, '#su-plug') + css.replace(/#su(?![-\w])/g, '#su-can') + LAYER; document.head.appendChild(st);   // the plug-in question and "What … can do" look like the setup dialog

let U = null, step = 0, mode = '', daw = '', teach = '', prov = 'gemini', loc = 'ollama', cliPick = 'claude', key = '', model = '', listen = true, msg = null, busy = false, liveLog = '', cliDone = null;
const DAWNAME = {live: 'Ableton Live', reaper: 'REAPER', hypnomix: 'HypnoDAW'};       // the DAWs the teacher courses exist for
const STEPNAME = Object.assign({hypnomix: 'HypnoDAW'}, DAWNAME);
const steps = () => ['Welcome', 'How you work', 'Your DAW', 'Guided course', 'Connect', STEPNAME[daw] || 'Connect your DAW', 'Extras', 'Done'];
const TEACHSTEP = 3, CONNECTSTEP = 4, DAWSTEP = 5, EXTRAS = 6, LAST = 7;
function skipStep(s) { return (s === TEACHSTEP && daw === 'other') || (s === CONNECTSTEP && mode === 'app'); }
function nextStep(s) { let n = Math.min(LAST, s + 1); while (n < LAST && skipStep(n)) n += 1; return n; }
function prevStep(s) { let n = Math.max(0, s - 1); while (n > 0 && skipStep(n)) n -= 1; return n; }
let poll = null, engPoll = null, engErrs = 0, engPollErr = '', engCancelling = false, opener = null, inerted = [], lastStep = -1, tested = '', closeAction = 'close', studioObs = null;
const ENG_POLL_MAX_ERR = 4;
const STUDIO_OVERLAY_IDS = new Set(['helpOverlay', 'exportOverlay', 'settingsOverlay', 'appOverlay', 'templatesModal', 'grooveDrummerOverlay', 'toast']);
const STUDIO_DIALOG_SEL = '.hx-confirm:not([hidden]), #helpOverlay:not([hidden]), #exportOverlay:not([hidden]), #settingsOverlay:not([hidden]), #appOverlay:not([hidden]), #templatesModal:not([hidden]), #grooveDrummerOverlay:not([hidden]), .hx-app-ov:not([hidden]), .dev-win-ov:not([hidden]), .sv-modal-backdrop:not([hidden]), .rv-wiki-ov:not([hidden]), .connect-pop:not([hidden]), .overlay:not([hidden]):not(#su), dialog[open], .modal.open, .ov.open';
// Only a web address becomes a link (a setup answer cannot put a script address behind one).
const ext = (u, t) => { u = String(u || ''); return /^https?:\/\//i.test(u) ? `<a href="${_esc(u)}" target="_blank" rel="noopener">${_esc(t || u.replace(/^https?:\/\//, ''))}</a>` : _esc(t || u); };
const list = (xs, cls) => `<ul class="${cls}">${_arr(xs).map(x => `<li>${_esc(x)}</li>`).join('')}</ul>`;
const _arr = v => (Array.isArray(v) ? v : []);
const _obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
// Every part of the setup answer the steps read is there (an older server, or a part that failed to load, leaves one out):
// a missing part shows an empty step instead of a blank dialog that cannot be closed.
function tidyState(u) {
  if (!u || typeof u !== 'object') throw new Error('HypnoMix sent an answer this page cannot read.');
  u.settings = _obj(u.settings); u.settings.providers = _arr(u.settings.providers);
  u.providers = _obj(u.providers); u.local = _obj(u.local);
  u.modes = _arr(u.modes).filter(m => m && m.id); u.daws = _arr(u.daws).filter(d => d && d.id);
  u.clis = _arr(u.clis); u.cli = _obj(u.cli); u.reaper = _obj(u.reaper); u.live = _obj(u.live);
  u.engine = tidyEngine(u.engine); u.extras = tidyExtras(u.extras);
  return u;
}
function tidyEngine(e) { e = _obj(e); e.versions = _arr(e.versions); return e; }
function tidyExtras(x) { x = _obj(x); x.extras = _arr(x.extras).filter(e => e && e.id); x.extras.forEach(e => { e.commands = _arr(e.commands); }); return x; }

function isStudioOverlayEl(el) {
  if (!el) return false;
  if (el.id && STUDIO_OVERLAY_IDS.has(el.id)) return true;
  const role = el.getAttribute && el.getAttribute('role');
  if (role === 'dialog' || role === 'alertdialog') return true;
  if (el.tagName === 'DIALOG') return true;
  const cl = el.classList;
  if (cl && typeof cl.contains === 'function') {
    for (const c of ['overlay', 'hx-confirm', 'hx-app-ov', 'dev-win-ov', 'sv-modal-backdrop', 'rv-wiki-ov', 'connect-pop', 'modal', 'ov']) {
      if (cl.contains(c)) return true;
    }
  }
  return false;
}

function activeStudioDialog() {
  if (!IN_DAW || typeof document === 'undefined' || typeof document.querySelectorAll !== 'function') return null;
  const su = document.getElementById('su');
  let els;
  try { els = document.querySelectorAll(STUDIO_DIALOG_SEL); } catch (_) { return null; }
  for (const el of els) {
    if (!el || el === su || (su && su.contains && su.contains(el))) continue;
    if (el.hidden) continue;
    if (el.style && el.style.display === 'none') continue;
    return el;
  }
  return null;
}

function stopStudioWatcher() {
  if (studioObs) { studioObs.disconnect(); studioObs = null; }
}

function removeDawBanner() {
  if (bannerPlaceObs) {
    if (typeof window.removeEventListener === 'function') window.removeEventListener('resize', bannerPlaceObs.again);
    if (bannerPlaceObs.ro) bannerPlaceObs.ro.disconnect();
    if (bannerPlaceObs.mo) bannerPlaceObs.mo.disconnect();
    if (bannerPlaceObs.every) clearInterval(bannerPlaceObs.every);
    bannerPlaceObs = null;
  }
  const b = document.getElementById('su-banner');
  if (b && b.remove) b.remove();
  else if (b && b.parentNode) b.parentNode.removeChild(b);
}

function yieldToStudioDialog() {
  if (!document.getElementById('su')) return;
  const keepDeferred = !!(U && !U.done);
  close({ restoreFocus: false, keepPending: keepDeferred, keepWatcher: keepDeferred });
  if (keepDeferred) showDawBanner(true);
}

function syncWithStudioDialogs() {
  if (!IN_DAW) return;
  const dlg = activeStudioDialog();
  const su = document.getElementById('su');
  if (dlg) {
    if (su) yieldToStudioDialog();
    const b = document.getElementById('su-banner');
    if (b) b.hidden = true;
    return;
  }
  const b = document.getElementById('su-banner');
  if (b && !su && !(U && U.done)) { b.hidden = false; try { placeDawBanner(); } catch (_) {} }
}

function watchStudioDialogs() {
  if (!IN_DAW || typeof MutationObserver !== 'function' || !document.body) return;
  stopStudioWatcher();
  const attrOpts = { attributes: true, attributeFilter: ['hidden', 'open', 'class', 'style'] };
  const obs = new MutationObserver(records => {
    for (const r of records) {
      if (r.type === 'childList' && r.addedNodes) {
        for (const n of r.addedNodes) {
          if (n && n.nodeType !== 3 && n.id !== 'su' && n.id !== 'su-banner' && isStudioOverlayEl(n)) {
            try { obs.observe(n, attrOpts); } catch (_) {}
          }
        }
      }
    }
    syncWithStudioDialogs();
  });
  obs.observe(document.body, { childList: true });
  for (const ch of [...(document.body.children || [])]) {
    if (ch && ch.id !== 'su' && ch.id !== 'su-banner' && isStudioOverlayEl(ch)) {
      try { obs.observe(ch, attrOpts); } catch (_) {}
    }
  }
  studioObs = obs;
}

/* The card's corner (bottom right) is where the docked Assistant keeps its header buttons and the end of its input in the
   Simple layout, so the card covered "Talk to AI", Menu and minimise. It now sits just above the Assistant, or beside it
   when there is no room above, and stays in its corner when the Assistant is somewhere else. The track headers of Arrange
   (Mute, Solo, volume) end in the same corner: the card then sits to the left of them. */
let bannerPlaceObs = null;
function placeDawBanner() {
  const b = document.getElementById('su-banner');
  if (!b || b.hidden || !b.getBoundingClientRect) return;
  placeByAssistant();
  if (b.style.visibility === 'hidden') return;
  const heads = document.querySelector('.arr-headers'), body = document.querySelector('.arr-body');
  if (!heads || !body || !heads.getBoundingClientRect) return;
  const start = document.getElementById('noEngine');                /* "Start the engine / Practice with the demo song" lies over the tracks: its corner is the free one */
  if (start && !start.hidden && start.getClientRects().length) return;
  const hr = heads.getBoundingClientRect(), dr = body.getBoundingClientRect(), br = b.getBoundingClientRect(), gap = 8;
  if (!(hr.width > 0 && br.left < hr.right && br.right > hr.left && br.top < Math.min(hr.bottom, dr.bottom) && br.bottom > Math.max(hr.top, dr.top))) return;
  const vw = window.innerWidth || document.documentElement.clientWidth || 0;
  if (hr.left - br.width - gap >= 8) b.style.right = Math.round(vw - hr.left + gap) + 'px';
}
function placeByAssistant() {
  const b = document.getElementById('su-banner');
  if (!b || b.hidden || !b.getBoundingClientRect) return;
  b.style.bottom = ''; b.style.right = ''; b.style.visibility = '';
  const vw = window.innerWidth || document.documentElement.clientWidth || 0;
  const vh = window.innerHeight || document.documentElement.clientHeight || 0;
  const gap = 8;
  /* The Gen AI panel fills the right edge: the card goes to its left, and waits while the panel leaves no room there. */
  const gen = document.getElementById('genSidebar'), gr = gen && !gen.hidden && gen.getBoundingClientRect ? gen.getBoundingClientRect() : null;
  if (gr && gr.width > 0 && gr.height > 0) {
    const w = b.getBoundingClientRect().width;
    if (gr.left - w - gap >= 8) b.style.right = Math.round(vw - gr.left + gap) + 'px';
    else { b.style.visibility = 'hidden'; return; }
  }
  const as = document.getElementById('assistant');
  if (!as || !as.getBoundingClientRect) return;
  const ar = as.getBoundingClientRect(), br = b.getBoundingClientRect();
  const cs = getComputedStyle(as);
  if (!(ar.width > 0 && ar.height > 0) || cs.display === 'none' || cs.visibility === 'hidden' || as.inert) return;      // inert: it waits behind the start screen
  if (!(br.left < ar.right && br.right > ar.left && br.top < ar.bottom && br.bottom > ar.top)) return;
  if (ar.top - br.height - gap >= 56) b.style.bottom = Math.round(vh - ar.top + gap) + 'px';          // above it (clear of the top bars)
  else if (ar.left - br.width - gap >= 8) b.style.right = Math.round(vw - ar.left + gap) + 'px';     // beside it
}

function watchBannerPlace() {
  if (bannerPlaceObs) return;
  const again = () => { try { placeDawBanner(); } catch (_) {} };
  if (typeof window.addEventListener === 'function') window.addEventListener('resize', again);
  const as = document.getElementById('assistant');
  const ro = (typeof ResizeObserver === 'function' && as) ? new ResizeObserver(again) : null;
  if (ro) ro.observe(as);
  const mo = (typeof MutationObserver === 'function') ? new MutationObserver(again) : null;
  if (mo) {
    if (as) mo.observe(as, { attributes: true, attributeFilter: ['hidden', 'class', 'style'] });
    const app = document.getElementById('app');
    if (app) mo.observe(app, { attributes: true, attributeFilter: ['class'] });      // gen-open: the Gen AI panel came or went
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-layout-mode', 'class'] });
  }
  /* tracks come and go and views change under the card, as under the offer of the tour */
  const every = typeof setInterval === 'function' ? setInterval(again, 600) : 0;
  bannerPlaceObs = { ro, mo, again, every };
}

function showDawBanner(startHidden) {
  if (!IN_DAW || !document.body) return;
  let b = document.getElementById('su-banner');
  if (!b) {
    b = document.createElement('section');
    b.id = 'su-banner';
    b.setAttribute('role', 'region');
    b.setAttribute('aria-label', APP_NAME + ' guided setup');
    b.innerHTML = `<div class="su-b-head"><b>Welcome to ${APP_NAME}</b><button type="button" class="su-b-x" data-su="skip" aria-label="Dismiss setup prompt">×</button></div>
      <p>Record, write, remix, mix and master in one place. Two minutes of setup show you what it can do, or start right away.</p>
      <div class="su-b-acts"><button type="button" class="su-b-go" data-su="open">Start setup</button><button type="button" class="su-b-skip" data-su="skip">Skip setup</button></div>`;
    document.body.appendChild(b);
  }
  b.hidden = !!startHidden;
  watchStudioDialogs();
  try { watchBannerPlace(); placeDawBanner(); } catch (_) {}   // placement is a nicety: never let it stop the card showing
}

function clearDawPending(action) {
  if (!IN_DAW || !window.HX) return;
  HX.setupPending = false;
  if (typeof HX.emit === 'function') HX.emit('setup:closed', { daw: daw || (U && U.daw) || '', action: action || 'close' });
}

let opening = null, asked = false;
function openOnce(force, atStep) {    // one open at a time: a double-click on Setup asks once
  if (opening && force && !asked) return track(opening.then(() => open(true, atStep)), true);      // the page's own look at its start is still under way: a click (or /#setup) is not lost in it
  return opening || track(open(force, atStep), force);
}
function track(p, force) {            // the open in progress, its failure said (when asked for) and never left unhandled
  asked = !!force;
  const mine = opening = p.catch(err => {
    clearDawPending('error');
    if (force) (typeof showMsg === 'function' ? showMsg : alert)((err && err.message) || 'Setup could not open.');
  });
  mine.then(() => { if (opening === mine) opening = null; });
  return mine;
}
async function open(force, atStep) {
  if (IN_DAW && window.HX) {
    if (!force && HX.api && HX.api.inApp === false) { HX.setupPending = false; return; }
    HX.setupPending = true;
  }
  try { U = tidyState(await _get('/api/setup/state')); } catch (e) { clearDawPending('error'); if (force) throw e; return; }
  const plLoad = _get('/api/setup/plugins').then(tidyPlugins, () => tidyPlugins(null));        // an older server has none: nothing is shown
  if (U.done && !force) { clearDawPending('already-done'); PL.data = await plLoad; pluginPrompt(); return; }
  if (CHAT_GUIDE && !force) return;      // the first run is guided in the chat (onboarding.js): one guide, not two
  plLoad.then(d => { PL.data = d; if (document.getElementById('su') && steps()[step] === 'Extras') draw(); });                 // never holds up the first screen
  // 'ardour' was saved by 0.3.0's Setup: the same DAW as 'hypnomix'
  mode = U.mode || ''; daw = U.daw === 'ardour' ? 'hypnomix' : (U.daw || '');
  if (IN_DAW && !daw && U.engine && (U.engine.available || (U.engine.versions && U.engine.versions.length))) {
    daw = 'hypnomix'; U.daw = 'hypnomix';
  }
  teach = U.teach_level || ''; step = force && U.done ? 1 : 0; msg = null; liveLog = ''; cliDone = null;
  if (atStep === 'extras') step = Math.max(0, steps().indexOf('Extras'));   // e.g. the Store's "Open in Setup → Extras"
  const sp = U.settings.provider, saved = (U.settings.providers.find(p => p.id === sp) || {}).key_hint;
  prov = U.providers[sp] && saved ? sp : U.providers.gemini || !Object.keys(U.providers).length ? 'gemini' : Object.keys(U.providers)[0];     // the recommended free start, unless a key is already saved
  if (sp === 'ollama' || sp === 'custom') loc = sp === 'ollama' ? 'ollama' : 'lmstudio';
  const availCli = (U.clis || []).find(c => c.available);
  if (sp === 'cli') cliPick = (U.settings.providers.find(p => p.id === 'cli') || {}).model || (availCli ? availCli.id : 'claude');
  else if (availCli) cliPick = availCli.id;
  tested = '';
  // On first load inside Studio (/daw/), never block Studio or its dialogs with a full-screen modal:
  // show a non-blocking welcome banner that opens the full wizard on click and yields to Studio dialogs.
  if (IN_DAW && !force && !U.done) {
    showDawBanner(!!activeStudioDialog());
    return;
  }
  removeDawBanner();
  if (!document.getElementById('su')) {
    opener = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    const d = document.createElement('div'); d.id = 'su'; d.className = 'su-enter'; document.body.appendChild(d);
    setTimeout(() => d.classList.remove('su-enter'), 200);
    inerted = [...document.body.children].filter(x => x !== d && x.id !== 'su-banner' && !['SCRIPT', 'STYLE'].includes(x.tagName) && !isStudioOverlayEl(x) && !x.inert);
    inerted.forEach(x => { x.inert = true; });          // the page behind the dialog takes no focus and no clicks while it is open
    lastStep = -1;
  }
  if (IN_DAW) watchStudioDialogs();
  engErrs = 0; engPollErr = ''; engCancelling = false; clearTimeout(engPoll); engPoll = null;
  draw();
  if (U.engine && U.engine.busy) refreshEngine();        // an add that was started before this window was opened: show its progress
}
function close(opts) {
  const o = opts || {};
  const d = document.getElementById('su'); if (d) d.remove();
  if (!o.keepBanner) removeDawBanner();
  clearTimeout(poll); poll = null; clearTimeout(engPoll); engPoll = null;
  engErrs = 0; engPollErr = ''; engCancelling = false;
  inerted.forEach(x => { x.inert = false; }); inerted = [];
  if (!o.keepWatcher) stopStudioWatcher();
  if (!o.keepPending) clearDawPending(closeAction);
  closeAction = 'close';
  const prev = opener; opener = null;
  if (o.restoreFocus !== false) {
    const back = prev && document.contains(prev) ? prev : (document.getElementById('main') || document.getElementById('app'));
    if (back && back.focus) back.focus({preventScroll: true});
  }
}
// Escape and "Skip setup" are the same thing: the setup is set aside for good, not just until the page is loaded again.
async function finish(a) {
  if (U) { U.done = true; U.daw = daw; }
  closeAction = a || 'finish';
  close();
  try { await _post('/api/setup/finish', { done: true, mode, daw, teach_level: teach }); } catch (_) {}
  if (typeof window.teachChanged === 'function') window.teachChanged();
  if (IN_DAW && window.HX) {
    const chosen = daw || (U && U.daw) || '';
    if (a === 'scan') {
      if (chosen === 'hypnomix' || !chosen) { if (typeof HX.setView === 'function') HX.setView('review'); }
      else if (typeof HX.openAppOverlay === 'function') HX.openAppOverlay('home');
      else location.href = '/#home';
    } else if (a === 'demo') {
      if (typeof HX.showDemo === 'function') HX.showDemo();
      else if (typeof HX.loadMock === 'function') HX.loadMock();
    } else if (a === 'teach') {
      if (typeof HX.openAppOverlay === 'function') HX.openAppOverlay('teach');
      else location.href = '/#teach';
    } else if (a === 'finish' && teach) {
      if (typeof HX.openAppOverlay === 'function') HX.openAppOverlay('teach');
    } else if (a === 'can') openCan();
    else if (/^go:/.test(a || '')) runGo(a.slice(3));
    return;
  }
  if (a === 'can') return openCan();
  if (/^go:/.test(a || '')) return runGo(a.slice(3));
  if (a === 'finish' && typeof go === 'function') go(teach ? 'teach' : mode === 'key' || mode === 'local' || mode === 'cli' ? 'chat' : 'home');
}
window.openSetup = (at) => openOnce(true, typeof at === 'string' ? at : undefined);

function draw() {
  const d = document.getElementById('su'); if (!d) return;
  const body = [welcome, choose, pickDaw, pickTeach, connect, dawStep, extras, done][step]();
  const isChoiceStep = step === 1 || step === 2 || step === 3;
  const hasSavedChoice = (step === 1 && !!mode) || (step === 2 && !!daw) || (step === 3);
  const canNext = (step !== 1 || mode) && (step !== 2 || daw);
  const showNext = step < LAST && (!isChoiceStep || hasSavedChoice);
  const fk = _focusKey(d);
  const visSteps = steps().map((s, i) => ({ s, i })).filter(x => !skipStep(x.i));
  d.innerHTML = `<div class="box" role="dialog" aria-modal="true" aria-label="HypnoMix setup">
    <div class="su-head"><div class="steps">${visSteps.map((x, idx) => `<span class="${x.i === step ? 'on' : ''}">${idx + 1}. ${x.s}</span>`).join('')}</div><button type="button" class="su-close" data-su="close" aria-label="Close setup">×</button></div>
    <div class="su-body">${body}</div>
    <div class="nav"><div>${step > 0 ? '<button class="ghost" data-su="back">Back</button>' : ''}
      <button class="ghost" data-su="skip">${step === LAST ? 'Close' : 'Skip setup'}</button></div>
      <div>${step < LAST ? (showNext ? `<button class="primary" data-su="next" ${canNext ? '' : 'disabled'}>${step === 0 ? 'Start' : 'Next'}</button>` : '<span class="small">Choose an option above to continue</span>') : '<button class="primary" data-su="finish">Finish</button>'}</div></div></div>`;
  // The keyboard stays in the dialog: on a new step it goes to the step's heading (a screen reader says where it is); within a step the control that had it gets it back.
  const same = step === lastStep && fk && _restoreFocus(d, fk);
  lastStep = step;
  if (!same) { const h = d.querySelector('h2'); if (h) { h.tabIndex = -1; h.focus({preventScroll: true}); } }
}
// Tab goes round inside the dialog (a browser without `inert` would let it out behind the dialog).
function trap(e, inBox) {
  const box = inBox || document.querySelector('#su .box'); if (!box) return;
  const f = [...box.querySelectorAll('a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])')].filter(x => x.offsetParent !== null);
  if (!f.length) return;
  const i = f.indexOf(document.activeElement);
  if (!box.contains(document.activeElement)) { e.preventDefault(); f[0].focus(); }
  else if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
  else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
}

// ---- What the app can do: one list for the first page of the setup, the last one, and Help -> What HypnoDAW Can Do. Each entry: a
// title, one plain sentence or two, and the places that open it ([key, label], see runGo).
const CAN = HAS_DAW ? [
  ['Record and play', 'Record your voice and your instruments, play software instruments, and build beats and loops.',
    [['record', 'Record'], ['beat', 'Make a beat'], ['loops', 'Play with loops']]],
  ['New parts that follow your playing', 'Ask for drums, bass, guitar or keys for the bars you choose. Each take comes on its own new track and follows your timing. Human Feel sets how closely.',
    [['part', 'Add a part'], ['feel', 'Human Feel']]],
  ['Remix and sample', 'Turn a song into a remix, split it into voice, drums, bass and the rest, turn audio into notes, or chop it onto pads. Splitting needs a free extra.',
    [['remix', 'Remix Mode'], ['stems', 'Split a song'], ['notes', 'Audio to notes']]],
  ['Sounds and effects', 'Our own instruments and effects, an amp studio for guitar and bass, and a Store full of free plug-ins.',
    [['amp', 'Amp & Tone Studio'], ['store', 'Store'], ['sounds', 'Browse sounds']]],
  ['Mix and master', 'Review finds clicks, late hits, flat notes and sounds that clash. You say yes or no to each fix, and can take it back. Auto-Mix adds gentle tone and compression for your style to the Master.',
    [['review', 'Review'], ['automix', 'Auto-Mix & Master'], ['time', 'Earlier versions']]],
  ['Ask, learn and share', 'Tell the Assistant what you want in plain words, take a course in the Teacher, or let your band listen and leave notes on their phones. AI is optional.',
    [['assistant', 'Assistant'], ['teach', 'Teacher'], ['share', 'Share']]],
] : [
  ['Listen and rate', 'Play every version of your songs in the Listening Zone. Give stars, and leave a note at the second you mean.',
    [['listen', 'Listening Zone']]],
  ['Talk about your song', 'Say what you want in plain words. Use an AI you already have, a free key, a free model on this computer, or no AI at all.',
    [['assistant', 'Assistant']]],
  ['Fix what is off', 'A scan finds clicks, late hits, flat notes, hiss and sounds that clash. You say yes or no to each fix, and can take it back.',
    [['scan', 'Scan a song']]],
  ['Mix and master', 'A folder of tracks becomes a balanced, mastered song, with a note that explains every move.',
    [['automix', 'Mix a folder of tracks'], ['master', 'Master a mix']]],
  ['Make new parts', 'Drum parts, bass lines, harmonies, echoes and textures, made from your own song.',
    [['workshop', 'Workshop']]],
  ['Work beside your DAW', 'It reads Ableton Live, REAPER and HypnoDAW projects, and works in the open Live or REAPER after your OK. Our own plug-ins come with it.',
    [['plugins', 'Plug-ins'], ['store', 'Store'], ['teach', 'Teacher']]],
];
const CAN_SAFE = 'Your recordings are never written over: new parts and fixes come on new tracks or as new files' + (HAS_DAW ? ', and Undo takes you a step back.' : '.');
const canLinks = go => `<div class="pills">${go.map(([k, label]) => `<button type="button" data-su="go" data-go="${_esc(k)}">${_esc(label)}</button>`).join('')}</div>`;
const canCards = links => `<div class="can">${CAN.map(([t, what, go]) => `<section><h3>${_esc(t)}</h3><p>${_esc(what)}</p>${links ? canLinks(go) : ''}</section>`).join('')}</div>`;

// Opens a place of the list. In HypnoDAW it is the menu entry of the same thing, so it behaves the same from here and from the menu.
const GO_DAW = {record: '[data-view-menu="record"]', beat: '#btnToolGrooveDrummer', loops: '[data-view-menu="session"]', feel: '#btnToolHumanFeel',
  remix: '[data-view-menu="remix"]', stems: '#btnToolStemSeparate', notes: '#btnToolSliceMidi', amp: '#btnToolAmpStudio', store: '#btnToolStore', sounds: '#btnCreateBrowse',
  review: '[data-view-menu="review"]', automix: '#btnToolAutomixGenres', teach: '#btnHelpTeacher', share: '#btnToolCollab'};
function runGo(k) {
  if (IN_DAW) {
    if (k === 'assistant') { if (HX.focusAssistant) HX.focusAssistant(); return; }
    if (k === 'part' && HX.studioTools) { HX.studioTools.matchPart('bass'); return; }   // the tool that follows the playing in the chosen bars
    if (k === 'time' && HX.studioTools) { HX.studioTools.timeTravel(); return; }        // the menu's entry would close a drawer that is open already
    if (!(GO_DAW[k] && HX.triggerNativeMenu && HX.triggerNativeMenu(GO_DAW[k])) && HX.toast) HX.toast('That does not open right now. Open a song first, then try again.', 3200);
    return;
  }
  if (k === 'daw') { location.href = '/daw/'; return; }
  if (k === 'plugins') { openOnce(true, 'extras'); return; }
  if ((k === 'automix' || k === 'master') && typeof openTool === 'function') { openTool(k, true); return; }
  const zone = k === 'listen' && typeof WS !== 'undefined' && WS ? 'listening' : 'home';
  if (typeof go === 'function') go({assistant: 'chat', workshop: 'create', store: 'store', teach: 'teach', listen: zone}[k] || 'home');
}

// "What HypnoDAW can do", any time after the setup too (Help, the command palette, the Assistant).
let canOpener = null;
function openCan() {
  if (document.getElementById('su-can')) return;
  canOpener = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
  const links = IN_DAW || !HAS_DAW;           // HypnoDAW's tabs opened on their own have no tracks to open these in
  const d = document.createElement('div'); d.id = 'su-can'; d.className = 'su-enter';
  d.innerHTML = `<div class="box" role="dialog" aria-modal="true" aria-labelledby="su-can-t">
    <div class="su-head"><div><h2 id="su-can-t" tabindex="-1">What ${APP_NAME} can do</h2></div><button type="button" class="su-close" data-can="close" aria-label="Close">×</button></div>
    <div class="su-body">${canCards(links)}<p class="small" style="margin:0;max-width:none">${_esc(CAN_SAFE)}</p></div>
    <div class="nav"><div><button type="button" class="ghost" data-can="close">Close</button></div>
      <div>${links ? '<button type="button" class="primary" data-can="setup">Open the setup</button>' : '<button type="button" class="primary" data-su="go" data-go="daw">Open HypnoDAW</button>'}</div></div></div>`;
  document.body.appendChild(d);
  setTimeout(() => d.classList.remove('su-enter'), 200);
  const h = d.querySelector('#su-can-t'); if (h && h.focus) h.focus({preventScroll: true});
}
function closeCan(refocus) {
  const d = document.getElementById('su-can'); if (!d) return;
  d.remove();
  const back = canOpener; canOpener = null;
  if (refocus && back && document.contains(back) && back.focus) back.focus({preventScroll: true});
}
window.openWhatItCanDo = openCan;
window.WHAT_IT_CAN_DO = CAN.map(([title, what]) => ({title, what}));      // the guide in the chat tells the same (onboarding.js)
document.addEventListener('click', e => {
  const d = document.getElementById('su-can'); if (!d) return;
  if (e.target === d) return closeCan(true);
  const b = e.target && e.target.closest ? e.target.closest('#su-can [data-can], #su-can [data-go]') : null; if (!b) return;
  closeCan(!b.dataset.go && b.dataset.can !== 'setup');
  if (b.dataset.go) runGo(b.dataset.go);
  else if (b.dataset.can === 'setup') openOnce(true);
});
document.addEventListener('keydown', e => {      // first in line: the page behind has its own Escape and letter keys
  const d = document.getElementById('su-can'); if (!d) return;
  if (e.key === 'Escape') { e.preventDefault(); closeCan(true); }
  else if (e.key === 'Tab') trap(e, d.querySelector('.box'));
  if (!e.metaKey && !e.ctrlKey) e.stopPropagation();
}, true);

function welcome() {
  return `<h2>Welcome to ${APP_NAME}</h2><p class="sub">${HAS_DAW
    ? 'A free studio for making music, from the first idea to the finished master. You play and decide. HypnoDAW helps when you ask.'
    : 'A helper for your songs, beside the music program you already use. You play and decide. HypnoMix helps when you ask.'}</p>
  ${canCards(false)}
  <p>${_esc(CAN_SAFE)}</p>
  <p class="small">Next: two minutes of setup. With or without an AI, every tool is there. ${HAS_DAW
    ? 'Already work in Ableton Live, REAPER or another program? Say so on the way, and HypnoMix, the helper inside this app, works beside it.'
    : 'Want a whole studio too? Choose HypnoDAW on the way: a free add-on, downloaded only when you click Add.'}</p>`;
}

const fmtInline = (s) => _esc(s).replace(/`([^`]+)`/g, '<code>$1</code>');
function choose() {
  return `<h2>How do you want to work?</h2><p class="sub">Pick one option to continue. Every tool is there in each of them; an AI only talks with you and does the clicking. Costs are rough estimates for one song, from scan to approved fixes (prices checked ${_esc(U.prices_checked)}).</p>
  <div class="modes">${U.modes.map(m => `<button class="mode choice ${mode === m.id ? 'sel' : ''}" data-mode="${_esc(m.id)}">
    <b>${_esc(m.title)}</b><span class="tag">${_esc(m.tag)}</span><p>${fmtInline(m.what)}</p>
    <div class="cost">${_esc(m.cost)}</div><div class="two">${list(m.pros, 'pro')}${list(m.cons, 'con')}</div></button>`).join('')}</div>`;
}

function connect() {
  if (mode === 'app') return `<h2>Nothing to connect</h2><p class="sub">You're working in the app on your own.</p>
    <p>${HAS_DAW ? 'Record something, make a beat, or open a song you already have.' : "Choose a song's project, a folder of its tracks or a mix, then listen, fix, mix and master it."} The <b>Teacher</b> and the <b>Wiki</b> show every step.</p>
    <p class="small">Later you can add an AI from the <b>Assistant</b> tab, or run this setup again.</p>`;
  if (mode === 'key') {
    if (!U.providers[prov] && Object.keys(U.providers).length) prov = Object.keys(U.providers)[0];
    const g = _obj(U.providers[prov]), saved = (U.settings.providers.find(p => p.id === prov) || {}).key_hint;
    if (!model) model = (U.settings.providers.find(p => p.id === prov) || {}).model || g.model;
    return `<h2>Connect an AI service</h2><p class="sub">The key stays on this computer (in ~/.hypnomix/ai.json, readable only by you) and goes only to that company.</p>
    <div class="pills">${Object.entries(U.providers).map(([k, v]) => `<button data-prov="${_esc(k)}" class="${k === prov ? 'sel' : ''}">${_esc(_obj(v).label || k)}${k === 'gemini' ? ' · free tier' : ''}</button>`).join('')}</div>
    <b>Get ${/^[aeiou]/i.test(g.label || '') ? 'an' : 'a'} ${_esc(g.label || 'API')} key</b> (${ext(g.url)})<ol>${_arr(g.steps).map(s => `<li>${_esc(s)}</li>`).join('')}</ol>
    <label class="f" for="su-key">API key ${saved ? `(saved: ${_esc(saved)}; paste a new one to replace it)` : ''}</label>
    <input type="password" id="su-key" autocomplete="off" spellcheck="false" placeholder="paste your key" value="${_esc(key)}">
    <label class="f" for="su-model">Model</label><input type="text" id="su-model" value="${_esc(model)}" spellcheck="false">
    ${g.listen ? `<label class="chk"><input type="checkbox" id="su-listen" ${listen ? 'checked' : ''}> <span>Also make it the <b>Listener</b>: the Assistant may offer to send a reduced mono copy of a bounce for notes by ear (about 1 to 5 cents a listen; free within Gemini's free-tier limits). Each listen waits for your click.</span></label>` : ''}
    <button class="act" data-su="test" ${busy ? 'disabled' : ''}>${busy ? 'Testing…' : 'Save and test'}</button>${msgHtml()}`;
  }
  if (mode === 'local') {
    if (!U.local[loc] && Object.keys(U.local).length) loc = Object.keys(U.local)[0];
    const g = _obj(U.local[loc]);
    if (!model) model = g.model || '';
    return `<h2>Use a model on this computer</h2><p class="sub">Free and private. Ollama is the simplest; LM Studio has a point-and-click model browser.</p>
    <div class="pills">${Object.entries(U.local).map(([k, v]) => `<button data-loc="${_esc(k)}" class="${k === loc ? 'sel' : ''}">${_esc(_obj(v).label || k)}</button>`).join('')}</div>
    <b>Set up ${_esc(g.label || loc)}</b> (${ext(g.url)})<ol>${_arr(g.steps).map(s => `<li>${_esc(s)}</li>`).join('')}</ol>
    <label class="f" for="su-model">Model name${loc === 'lmstudio' ? ' (as LM Studio shows it; empty = the first model it lists)' : ''}</label>
    <input type="text" id="su-model" value="${_esc(model)}" spellcheck="false">
    <button class="act" data-su="test" ${busy ? 'disabled' : ''}>${busy ? 'Testing…' : 'Test the connection'}</button>${msgHtml()}
    <p class="small">Small models sometimes misread a report or call a command wrong; the Assistant still asks before anything changes a set.</p>`;
  }
  if (mode === 'cli') {
    const clis = U.clis || [];
    const cur = clis.find(c => c.id === cliPick) || clis[0];
    return `<h2>Use an installed AI CLI</h2><p class="sub">Run your existing Claude Code, OpenAI Codex CLI, or Google Gemini CLI subscription directly inside HypnoMix — no API key needed. HypnoMix never reads or stores your CLI credentials.</p>
    <div class="pills">${clis.map(c => `<button data-clipick="${_esc(c.id)}" class="${c.id === cliPick ? 'sel' : ''}">${_esc(c.name)} (${_esc(c.executable)}) · ${c.available ? 'detected' : 'not found'}</button>`).join('')}</div>
    ${cur ? (cur.available
      ? `<div class="msg ok">${_esc(cur.name)} detected at <code>${_esc(cur.path)}</code>.</div>`
      : `<div class="msg bad">${_esc(cur.name)} (<code>${_esc(cur.executable)}</code>) was not found on this computer. Install it, run <code>${_esc(cur.login_cmd)}</code> once in a terminal to sign in, then try again.</div>`) : ''}
    <button class="act" data-su="test" ${busy || !(cur && cur.available) ? 'disabled' : ''}>${busy ? 'Saving…' : 'Save and use this CLI'}</button>${msgHtml()}
    <p class="small">All HypnoMix safety gates stay active: read-only checks run automatically, and any mutating change still waits for your click.</p>`;
  }
  return desktop();
}
// ---- "Connect my agent": the exact text for each AI program, and where it goes. Nothing is written into that program's settings here.
let agents = null, agPick = 'claude', agSaid = '', agTest = null;      // agents: null while it loads, [] when this app has none
function connectAgent() {
  if (agents === null) { agents = []; _get('/api/setup/agent').then(r => { agents = _arr(_obj(r).programs).filter(p => p && p.id && p.text); if (agents.length && document.getElementById('su')) draw(); }, () => { agents = null; }); }
  const p = _arr(agents).find(x => x.id === agPick) || _arr(agents)[0];
  if (!p) return '';
  const box = (text, i) => `<pre tabindex="0" style="white-space:pre-wrap;overflow-wrap:anywhere;margin:4px 0">${_esc(text)}</pre><p><button type="button" data-su="agcopy${i}">Copy</button></p>`;
  return `<h3 style="margin:18px 0 4px;font-size:1.1rem">Connect my agent</h3>
  <p class="small">This gives your AI program your taste, your songs and the scan reports. It can suggest notes; they wait for your OK in Memory &amp; Tastes. It can't change a song this way.</p>
  <div class="pills" role="group" aria-label="Your AI program">${agents.map(x => `<button type="button" data-agent="${_esc(x.id)}" class="${x.id === p.id ? 'sel' : ''}" aria-pressed="${x.id === p.id}">${_esc(x.name)}</button>`).join('')}</div>
  <p style="margin-top:10px">${_esc(p.where)}</p>${box(p.text, 1)}
  ${p.also ? `<p class="small">${_esc(p.also)}</p>` : ''}${p.more ? box(p.more, 2) : ''}
  <button type="button" data-su="agtest" ${busy ? 'disabled' : ''}>${agTest === 'run' ? 'Testing…' : 'Test'}</button> <span class="small">Starts HypnoMix's side once and asks it for your taste.</span>
  <div role="status">${agSaid ? `<p class="small">${_esc(agSaid)}</p>` : ''}${agTest && agTest !== 'run' ? `<div class="msg ${agTest.ok ? 'ok' : 'bad'}">${agTest.ok ? `It works: ${Number(agTest.tools) || 0} tools. Your agent gets this:<pre style="white-space:pre-wrap;overflow-wrap:anywhere;margin:6px 0 0">${_esc(String(agTest.text || '').replace(/^<file-data>\n|\n<\/file-data>$/g, ''))}</pre>` : 'The test did not work: ' + _esc(agTest.error || 'no answer') + '.'}</div>` : ''}</div>`;
}
async function copyText(text) {
  try { if (navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(text); return true; } } catch (_) { /* blocked: the old way */ }
  const t = document.createElement('textarea'); t.value = text; t.style.cssText = 'position:fixed;opacity:0';
  (document.getElementById('su') || document.body).appendChild(t); t.select();
  let ok = false; try { ok = document.execCommand('copy'); } catch (_) { /* said below */ }
  t.remove(); return ok;
}
function desktop() {
  const c = _obj(cliDone || U.cli), win = U.platform === 'windows';
  const folder = c.agent_dir;
  return `<h2>Let a desktop AI app drive HypnoMix</h2><p class="sub">Recommended to start ($20 / month): <b>Claude Code (Opus 5.5)</b> or <b>Google Antigravity (Neon 4)</b>. Codex, Cursor and other agents that read AGENTS.md work too.</p>
  <ol><li>Choose a desktop agent (both start at $20 / month): <b>Claude Code (Opus 5.5)</b> via ${ext('https://claude.com/download', 'claude.com/download')} / ${ext('https://claude.com/product/claude-code', 'claude.com/product/claude-code')}, or <b>Google Antigravity (Neon 4)</b> via ${ext('https://antigravity.google', 'antigravity.google')}.</li>
  <li>Click the button below: it makes a <code>hypnomix</code> command that runs this app's own copy, and an <b>AI agent</b> folder with the instructions (<code>CLAUDE.md</code> and <code>AGENTS.md</code>) the agent reads.</li></ol>
  <button class="act" data-su="cli" ${busy ? 'disabled' : ''}>${c.command && c.agent_ready ? 'Make them again' : 'Make the command and folder'}</button>
  ${c.agent_ready ? `<div class="msg ok">${c.command ? `Ready. Command: <code>${_esc(c.command)}</code>` : 'The folder is ready. The command is made when you click the button.'}<br>Folder: <code>${_esc(folder)}</code></div>
  ${c.command && !c.on_path && !win ? `<p class="small">So that <code>hypnomix</code> works in Terminal, run this once, then open a new Terminal window:</p><pre>echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc</pre>` : ''}
  <b>Then</b><ol><li><b>Claude Code (Opus 5.5)</b>: open the <b>Code</b> tab in the Claude desktop app (or run <code>cd "${_esc(folder)}" && claude</code>), choose the folder above, and say: <i>"Read CLAUDE.md, run hypnomix doctor, then scan my song: (drag the .als file in)"</i>.</li>
  <li><b>Google Antigravity (Neon 4)</b>: open the folder above as your workspace and say: <i>"Read AGENTS.md, run hypnomix doctor, then scan my song"</i>.</li>
  <li><b>Other agents (Codex, Cursor, etc.)</b>: open that folder in it; it reads <code>AGENTS.md</code>.</li></ol>` : ''}${msgHtml()}
  ${connectAgent()}
  ${c.agent_ready && _arr(c.skills).length ? `<p class="small">Claude Code finds the HypnoMix skills in the folder on its own (${_arr(c.skills).map(x => _esc(x)).join(', ')}): for a new song, ask for a <b>first pass</b>.</p>` : ''}
  <p class="small">The app stays useful alongside: review findings with the A/B players while the agent works. The optional extras (reference matching, your own plug-ins, stem separation) are on the <b>Extras</b> step.</p>`;
}

function pickDaw() {
  const pick = d => `<button class="mode choice ${daw === d.id ? 'sel' : ''}" data-daw="${_esc(d.id)}"><b>${_esc(d.title)}</b><p>${_esc(d.note)}</p></button>`;
  return `<h2>Which DAW do you use?</h2><p class="sub">Your DAW is the program you record and mix in. New to this, or want everything in one place? Choose <b>HypnoDAW</b>. It is free. Already have one? Choose it, and <b>HypnoMix</b> works beside it. You can change this anytime.</p>
  <div class="modes" style="grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr))">${U.daws.map(pick).join('')}</div>`;
}

function pickTeach() {
  return `<h2>Want a guided course?</h2>
  <p class="sub">Pick one option to continue. Teacher mode opens a guided course in the <b>Teacher</b> tab for ${_esc(DAWNAME[daw] || 'your DAW')} — no AI needed${mode === 'key' || mode === 'local' || mode === 'cli' ? '; the Assistant can explain any step in more detail' : ''}. ${daw === 'live' || daw === 'reaper' ? `HypnoMix can do the hands-on steps in ${DAWNAME[daw]} for you, asking first each time.` : daw === 'hypnomix' ? 'For HypnoDAW it shows you where to click, and you make each change yourself.' : 'Courses exist for Live, REAPER and HypnoDAW.'}</p>
  <div class="modes" style="grid-template-columns:1fr 1fr">${[
    ['', 'No thanks', 'Straight to the app. You can start a course any time from the Teacher tab.'],
    ['tour', daw === 'hypnomix' ? 'Show me HypnoDAW' : 'Show me HypnoMix', `For people who already record and mix: ${daw === 'hypnomix' ? 'your way around HypnoDAW' : `HypnoMix with ${DAWNAME[daw] || 'your DAW'}`}, the devices we've built for it, the song card, A/B inside the DAW, the mastering chain.`],
    ['101', 'The 101 crash course', 'New to audio? The words and the screen, recording to a click (with a drum beat to play over, if you like), arming a track and setting the input gain, each effect as you add it, mastering, then the tour of the app.'],
    ['az', 'The complete course, A to Z', 'Everything, from what sound is: gear and rooms, recording, editing, mixing and mastering in depth, releasing a song, troubleshooting and cheat sheets, with audio examples, quizzes and a glossary. The 101 crash course is inside it.'],
  ].map(([id, t, d]) => `<button class="mode choice ${teach === id ? 'sel' : ''}" data-teach="${id}" ${daw === 'other' && id ? 'disabled' : ''}><b>${t}</b><p>${_esc(d)}</p></button>`).join('')}</div>`;
}

function engineWhat() {
  const E = U.engine || {}, what = E.what || '';
  return E.size_text && what ? what.replace(/about 30 MB(?: \(about 105 MB once unpacked\))?/, E.size_text) : what;
}
function engineMinOs() {
  const m = (U.engine && U.engine.min_os) || '';
  return m ? (/or later|\)/i.test(m) ? m : `${m} or later`) : '';
}
function dawStep() {
  if (daw === 'reaper') {
    const r = U.reaper;
    return `<h2>REAPER</h2><p class="sub">Optional: lets HypnoMix work in the open REAPER (the mastering chain, the review panel${teach ? ', and the lessons\' hands-on steps' : ''}). Reading and scanning projects works without it.</p>
    ${r.running ? '<div class="msg ok">The bridge is running in REAPER.</div>' : `<p>The bridge is a script that runs inside REAPER while it's open. Nothing is installed and no REAPER setting changes; it stops when REAPER quits.</p>
    <button class="act" data-su="reaper" ${busy || !r.found ? 'disabled' : ''}>${busy ? 'Starting…' : 'Start the bridge (opens REAPER if it\'s closed)'}</button>
    ${r.found ? '' : '<div class="msg bad">REAPER wasn\'t found on this computer. Install it from reaper.fm, then come back.</div>'}`}${msgHtml()}
    <p class="small">Next time, start it from a terminal with <code>hypnomix reaper start</code>, or from this step. See Wiki → HypnoMix in REAPER.</p>`;
  }
  if (daw === 'ardour') return `<h2>HypnoDAW</h2><p class="sub">Nothing to install for scanning.</p>
    <p>HypnoMix reads HypnoDAW sessions (<code>.ardour</code>) and scans them: on the Songs tab, choose the session folder (or its <code>.ardour</code> file). In these pages the changes you approve are listed for you to make by hand.</p>
    ${teach ? '<p>The Teacher tab shows you where to click in HypnoDAW for every step.</p>' : ''}<p class="small">See Wiki → HypnoDAW.</p>`;
  if (daw === 'hypnomix') {
    if (U.engine && U.engine.bundled) {
      return `<h2>HypnoDAW</h2><p class="sub">Built in and ready, with no extra download: record, write, remix, mix and master.</p>
      <div class="msg ok">HypnoDAW is included and ready to open.</div>${msgHtml()}
      <p class="small">${_esc(U.engine.licence)}</p>`;
    }
    const needAdd = !!(U.engine && U.engine.available && !U.engine.busy && !(U.engine.versions && U.engine.versions.length));
    return `<h2>HypnoDAW${U.engine && U.engine.beta ? ' <span class="small" style="border:1px solid currentColor;border-radius:4px;padding:0 4px;vertical-align:middle">beta</span>' : ''}</h2><p class="sub">${_esc(engineWhat())}</p>
    ${engineAct(true)}${needAdd ? '<div class="msg"><b>Click Add HypnoDAW above</b> to download and install the built-in DAW engine now — or click Next to add it later from <b>Setup → Extras</b>.</div>' : ''}${msgHtml()}
    <p class="small">${_esc(U.engine && U.engine.licence)} Remove it any time here (Setup → Extras). The Studio tab starts working once it is added.</p>`;
  }
  if (daw === 'other') return `<h2>Your DAW</h2><p class="sub">Nothing to install.</p>
    <p>Export every track as a WAV from the same start point (most DAWs call it "export stems" or "bounce tracks"), put them in one folder, and scan that folder on the Songs tab. Repaired audio comes back as new files.</p><p class="small">See Wiki → Any other DAW.</p>`;
  return live();
}

function live() {
  const l = U.live;
  if (l.installed && teach && !l.teach_ready) return `<h2>Ableton Live</h2><div class="msg ok">Connected: the AbletonOSC remote script is installed.</div>
    <p>Teacher mode adds drum beats and new tracks in Live, which needs this version's copy of the script. Updating keeps a backup of the old one.</p>
    <button class="act" data-su="live" ${busy ? 'disabled' : ''}>${busy ? 'Copying…' : 'Update the connection'}</button>${msgHtml()}
    <p class="small">Then restart Live.</p>${liveLog ? `<pre>${_esc(liveLog)}</pre>` : ''}`;
  if (l.installed) return `<h2>Ableton Live</h2><div class="msg ok">Connected: the AbletonOSC remote script is installed in Live's User Library.</div>
    <p>If Live doesn't answer yet: restart Live, then <b>Settings → Link, Tempo &amp; MIDI → Control Surface: AbletonOSC</b>.</p>${liveLog ? `<pre>${_esc(liveLog)}</pre>` : ''}`;
  return `<h2>Connect to Ableton Live</h2><p class="sub">Optional: lets HypnoMix read and control the open set. Scanning set files works without it.</p>
    <p>This copies the AbletonOSC remote script into Live's User Library${l.ableton ? '' : ' (no Ableton folder was found on this computer: it will be created)'}. A different copy already there is backed up first. Nothing else in Live changes.</p>
    <button class="act" data-su="live" ${busy ? 'disabled' : ''}>${busy ? 'Copying…' : 'Connect to Live'}</button>${msgHtml()}
    <p class="small">Then restart Live and choose <b>Settings → Link, Tempo &amp; MIDI → Control Surface: AbletonOSC</b>.</p>`;
}

function extras() {
  const X = U.extras = tidyExtras(U.extras), rows = X.extras.filter(e => !e.included), inc = X.extras.filter(e => e.included), minOs = engineMinOs();
  return `${pluginsPanel(false)}<h2>Optional extras</h2><p class="sub">${U.engine.bundled ? 'HypnoDAW is built into this app.' : "HypnoDAW is its own download from the project's release page, and only when you click Add."} The extras below it each add a few commands: install any of them now or later (the Setup button brings you back here). They download from PyPI, some from their author's own page${X.bundled ? ` into <code>${_esc(X.where)}</code>, outside the app, so updating the app keeps them` : ` into this Python (<code>${_esc(X.where)}</code>)`}.</p>
  <div class="cost" style="padding:10px 12px"><b>HypnoDAW</b>${U.engine.beta ? ' <span class="small" style="border:1px solid currentColor;border-radius:4px;padding:0 4px">beta</span>' : ''}${U.engine.supported === false || U.engine.bundled ? '' : ` <span class="small">· ${_esc(U.engine.size_text)}${minOs ? ` · ${_esc(minOs)}` : ''} · GNU GPL</span>`}
    ${U.engine.supported === false ? engineAct(false) : `${U.engine.bundled ? '' : `<p style="margin:4px 0">${_esc(engineWhat())}</p>`}${engineAct(false)}
    <p class="small" style="margin:4px 0">${_esc(U.engine.licence)}</p>`}</div>
  ${rows.map(e => `<div class="cost" style="padding:10px 12px">
    <b>${_esc(e.title)}</b> <span class="small">· ${_esc(e.size)} · ${_esc(e.license)}</span>
    <p style="margin:4px 0">${_esc(e.what)}${e.commands.length ? ` <span class="small">Commands: ${e.commands.map(c => `<code>${_esc(c)}</code>`).join(', ')}</span>` : ''}</p>
    ${e.installed ? '<div class="msg ok" style="margin:4px 0">Installed.</div>'
      : e.supported === false ? `<div class="msg" style="margin:4px 0;opacity:0.75">${_esc(e.unsupported_reason || 'Not supported on this computer.')}</div>`
      : `<button class="act" data-extra="${_esc(e.id)}" ${e.running || (!e.no_pip && !X.pip) ? 'disabled' : ''}>${e.running ? 'Installing…' : e.ok === false ? 'Try again' : 'Install'}</button>`}
    ${e.log && (e.running || e.ok === false) ? `<pre style="max-height:160px;overflow:auto">${_esc(String(e.log).split('\n').slice(-14).join('\n'))}</pre>` : ''}
    ${e.ok === false && !e.running ? '<div class="msg bad" style="margin:4px 0">It did not install: the last lines are above. Nothing in the app changed.</div>' : ''}</div>`).join('')}
  ${!X.pip ? (X.bundled ? '<div class="msg bad">This copy of the app can\'t install extras. Download the newest installer from the HypnoMix site and install it over this one.</div>'
    : '<div class="msg bad">This Python has no pip, and uv isn\'t on the PATH. From source, in a terminal in the HypnoMix folder: <code>uv pip install -e ".[reference,plugins,ml]"</code> (or only the ones you want).</div>') : ''}
  ${msgHtml()}
  <p class="small">The GPL-3.0 extras are separate projects, so HypnoMix itself stays MIT: you download them from their authors, and using them is fine for any music, commercial too. Stem separation may not install on Intel Macs (PyTorch has stopped building for them). Already included: ${inc.map(e => _esc(e.title)).join(', ')}.</p>`;
}

// HypnoDAW: what is added, the one button that adds it (only on a click), progress, and Remove. rich: the DAW step (says the
// choice is remembered while there is nothing to add); Extras shows the state only.
function engineAct(rich) {
  const E = U.engine = tidyEngine(U.engine), j = E.job || {}, mb = n => Math.round((Number(n) || 0) / 1e6) + ' MB';
  if (E.busy) {
    const size = Number(j.size) || 0, pct = size > 0 ? Math.max(0, Math.min(100, Math.round(100 * (Number(j.got) || 0) / size))) : 0;
    const canCancel = j.status !== 'installing';
    const what = engCancelling
      ? 'Cancelling…'
      : ({downloading: `Downloading ${mb(j.got)} of ${mb(j.size)}…`, verifying: 'Checking the fingerprint…', unpacking: 'Unpacking…', checking: 'Checking the kit…'}[j.status] || 'Putting it in place…');
    return `<div class="small">${_esc(what)}</div><div class="bar"><i style="width:${pct}%"></i></div>${canCancel ? `<button type="button" class="ghost" style="margin-top:6px" data-engine="cancel" ${engCancelling ? 'disabled' : ''}>${engCancelling ? 'Cancelling…' : 'Cancel'}</button>` : ''}`;
  }
  const errText = engPollErr || (j.status === 'error' && j.error ? j.error : '');
  const err = errText ? `<div class="msg bad" style="margin:4px 0">${_esc(errText)}</div>` : '';
  if (E.bundled && !(E.versions && E.versions.length)) {
    return `<div class="msg ok" style="margin:4px 0">HypnoDAW is built into this app — ready to use with no extra download.</div>${err}`;
  }
  const rm = E.versions.length ? `<button class="act" style="background:transparent;color:var(--tx0,var(--ink,#f2f5fa));border:1px solid var(--line2,var(--line,#374357))" data-engine="remove" ${E.running ? 'disabled' : ''}>Remove HypnoDAW</button>${E.running ? ' <span class="small">Close the DAW view first: it is running.</span>' : ''}` : '';
  if (E.available && E.current) return `<div class="msg ok" style="margin:4px 0">${_esc(E.message)}</div>${err}${rm}`;
  if (E.available) return `<p style="margin:4px 0">${_esc(E.message)}</p>${err}<button class="act" data-engine="install">${E.needs_update ? 'Update HypnoDAW' : 'Add HypnoDAW'}</button> ${rm}`;
  if (E.supported === false) return `<p style="margin:4px 0">${_esc(E.message)}</p>${err}`;
  return `<p style="margin:4px 0">${_esc(E.message)}${rich ? ' Your choice is remembered, and nothing is downloaded. When one is published for this computer it is added from here, only when you click.' : ''}</p>${err}${rm}`;
}

async function refreshEngine() {
  clearTimeout(engPoll); engPoll = null;
  if (!document.getElementById('su')) return;
  try {
    const next = await _get('/api/setup/engine');
    if (!document.getElementById('su')) return;
    if (!next || typeof next !== 'object') throw new Error('unreadable');      // counts as a missed answer
    U.engine = tidyEngine(next);
    engErrs = 0; engPollErr = ''; engCancelling = false;
    if (step === EXTRAS || (step === DAWSTEP && daw === 'hypnomix')) draw();
    if (U.engine.busy) {
      engPoll = setTimeout(refreshEngine, 1000);
    } else if (typeof dawTab === 'function') {
      dawTab();      // the Studio tab appears (or goes) with the engine, without waiting for the page's own look
    }
  } catch (_) {
    if (!document.getElementById('su')) return;
    engErrs += 1;
    if (U.engine && U.engine.busy && engErrs < ENG_POLL_MAX_ERR) {
      const delay = Math.min(8000, 1000 * (1 << (engErrs - 1)));
      engPoll = setTimeout(refreshEngine, delay);
      return;
    }
    if (U.engine) U.engine = Object.assign({}, U.engine, { busy: false });
    engCancelling = false;
    engPollErr = 'Lost connection while checking HypnoDAW status. Check that HypnoMix is running, then try again.';
    if (step === EXTRAS || (step === DAWSTEP && daw === 'hypnomix')) draw();
  }
}

// One chain at a time, and none once the dialog is closed (an answer that came after Close used to start it again).
let extrasAsking = false;
async function refreshExtras() {
  clearTimeout(poll); poll = null;
  if (extrasAsking || !document.getElementById('su')) return;
  extrasAsking = true;
  let ok = true;
  try { U.extras = tidyExtras(await _get('/api/setup/extras')); } catch (_) { ok = false; }
  finally { extrasAsking = false; }
  if (!document.getElementById('su')) return;
  if (ok && step === EXTRAS) draw();
  clearTimeout(poll); poll = U.extras && U.extras.extras.some(e => e.running) ? setTimeout(refreshExtras, ok ? 1500 : 4000) : null;
}

function done() {
  const m = U.modes.find(x => x.id === mode), E = tidyEngine(U.engine);
  const ASK = `Open the <b>Assistant</b> and tell it what you want, in your own words: "${HAS_DAW ? 'Make a beat for this song' : 'Do a first pass on my song'}", "What is wrong with my mix?" or "Master this".`;
  const next = teach ? `Open the <b>Teacher</b> tab: ${teach === 'tour' ? `the tour starts with how HypnoMix works and connecting it to ${_esc(DAWNAME[daw] || 'your DAW')}` : teach === 'az' ? 'the course starts with what sound is' : `the first lesson is the words and the screen of ${_esc(DAWNAME[daw] || 'your DAW')}`}. Go at your own pace; it remembers where you are.` : { app: HAS_DAW ? 'Record something, make a beat, or open a song you already have.' : 'Drop in a song or a folder of tracks, and start with one of these.', key: ASK, local: ASK, cli: ASK,
    desktop: 'Open your AI app in the AI agent folder and tell it what you want: a first pass on a song, a new part, a mix or a master.' }[mode] || '';
  const ai = (mode === 'key' || mode === 'local' || mode === 'cli') && tested !== 'ok';      // asked for an AI, and no test of it passed here: do not say it is set
  const aiNote = !ai ? '' : tested === 'bad'
    ? `<div class="msg bad">The AI is not connected yet: the last connection test did not pass. Open the <b>Assistant</b> tab to ${mode === 'key' ? 'add or fix the key' : 'check the connection'}. Everything else works without it.</div>`
    : `<div class="msg">The AI connection was not tested in this setup. If you already added ${mode === 'key' ? 'a key' : 'a local model'}, it is still saved; to add or check ${mode === 'key' ? 'one' : 'it'}, open the <b>Assistant</b> tab. Everything else works without it.</div>`;      // an untested AI is not "not connected": an earlier session may have saved a working one
  const pill = (k, label) => `<button type="button" data-su="go" data-go="${k}">${label}</button>`;
  const all = `<button type="button" data-su="can">Everything ${APP_NAME} can do</button>`;
  const quick = !IN_DAW ? (HAS_DAW ? '' : `<div class="pills" style="margin-top:12px">${pill('scan', 'Scan a song')}${pill('listen', 'Listening Zone')}${pill('workshop', 'Make a part')}${all}</div>`)
    : `<div class="pills" style="margin-top:12px">${pill('record', 'Record something')}${pill('beat', 'Make a beat')}<button type="button" data-su="scan">${daw === 'hypnomix' || !daw ? 'Open Review &amp; Scan' : 'Scan a song'}</button><button type="button" data-su="demo">Load demo song</button>${teach ? '<button type="button" data-su="teach">Open Teacher</button>' : ''}${all}</div>`;
  return `<h2>${ai ? 'Setup saved' : "You're set"}</h2>${aiNote}<p class="sub">${m ? _esc(m.title) : 'Setup'}${daw ? ' · ' + _esc((U.daws.find(d => d.id === daw) || {}).title || DAWNAME[daw] || '') : ''}${daw === 'hypnomix' && !(IN_DAW && HX.mode === 'engine') ? (E.versions.length || E.bundled ? ' (added)' : ' (not added yet)') : ''}${daw === 'live' && U.live.installed ? ' · Live connected' : ''}${teach === 'tour' ? ' · teacher mode: the tour' : teach === '101' ? ' · teacher mode: the 101 course' : teach === 'az' ? ' · teacher mode: the complete course' : ''}</p>
    <p>${next}</p>${quick}<p class="small">Change any of this later: ${IN_DAW ? '<b>Help</b>, then <b>Guided Setup Wizard</b>, or the Assistant\'s settings' : CHAT_GUIDE ? '<b>Setup</b> under <b>More</b>, or the button with the AI\'s name above the chat' : 'the <b>Setup</b> button at the top, or the Assistant\'s settings'}. The Wiki's "Choosing how to work with AI" compares the options in more detail.</p>`;
}

// a step the person still has to do (paste the key first) is not a bug to report: only a real failure offers Report this
function msgHtml() { return msg ? `<div class="msg ${msg.ok ? 'ok' : 'bad'}">${msg.html}${msg.ok || msg.input ? '' : ' <button type="button" data-report="banner">Report this</button>'}</div>` : ''; }
function keep() {
  const k = document.getElementById('su-key'), m = document.getElementById('su-model'), l = document.getElementById('su-listen');
  if (k) key = k.value.trim(); if (m) model = m.value.trim(); if (l) listen = l.checked;
}

async function test() {
  keep(); busy = true; msg = null; draw();
  const body = mode === 'local'
    ? (loc === 'ollama' ? { provider: 'ollama', model } : { provider: 'custom', base_url: _obj(U.local.lmstudio).base_url, key: 'lm-studio', model })
    : mode === 'cli'
    ? { provider: 'cli', model: cliPick }
    : { provider: prov, key, model, ...(_obj(U.providers[prov]).listen ? { listen_provider: listen ? prov : '' } : {}) };
  try {
    // An answer that is not JSON (a proxy page, a restart) is a failed test with a plain sentence, not Safari's
    // "The string did not match the expected pattern."
    const r = await fetch('/api/setup/connect', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Hypnomix': _tok() }, body: JSON.stringify(body) })
      .then(res => res.json().catch(() => ({ ok: false, error: res.ok ? 'HypnoMix sent an answer this page cannot read.' : `The request failed (${res.status}).` })));
    if (r.settings && typeof r.settings === 'object') { U.settings = r.settings; U.settings.providers = _arr(U.settings.providers); }
    tested = r.ok ? 'ok' : 'bad';
    if (r.ok && r.model) model = r.model;       // none typed: the server used the first one the model server lists
    msg = r.ok ? { ok: true, html: `Connected. ${Number(r.count) || 0} model${r.count === 1 ? '' : 's'} available${model ? `; the Assistant will use <code>${_esc(model)}</code>${r.model ? ' (the first one listed: type another name above to change it)' : ''}` : ''}.` }
               : { ok: false, html: _esc(r.error || 'It did not connect.'), input: !!r.input };
    if (r.ok) key = '';
  } catch (e) { tested = 'bad'; msg = { ok: false, html: _esc(e instanceof TypeError ? 'HypnoMix did not answer. Check that it is still running, then try again.' : (e && e.message) || String(e)) }; }
  busy = false; draw();
}

document.addEventListener('click', async e => {
  const suEl = document.getElementById('su');
  if (!suEl) {
    const ba = e.target && e.target.closest ? e.target.closest('#su-banner [data-su]') : null;
    if (ba) {
      const act = ba.dataset && ba.dataset.su;
      if (act === 'open') return openOnce(true);
      if (act === 'skip') return finish('skip');
      return;
    }
    const b = e.target && e.target.closest ? e.target.closest('[data-setup]') : null;
    if (b) openOnce(true);
    return;
  }
  if (e.target === suEl) {
    return (U && U.done) ? close() : finish('skip');
  }
  const t = e.target && e.target.closest ? e.target.closest('[data-su],[data-engine],[data-mode],[data-prov],[data-loc],[data-clipick],[data-extra],[data-daw],[data-teach],[data-agent]') : null; if (!t || !t.closest('#su')) return;
  keep();
  if (t.dataset.engine) {                       // the one place anything is fetched or removed: a click on its button; the request carries nothing
    if (t.disabled) return;
    t.disabled = true;                          // one click, one request: a double-click on Add does not download twice
    msg = null; engErrs = 0; engPollErr = '';
    const act = t.dataset.engine;
    if (act === 'cancel') { engCancelling = true; draw(); }
    try {
      U.engine = tidyEngine(await _post('/api/setup/engine/' + act, {}));
      engCancelling = false;
    } catch (err) {
      engCancelling = false; t.disabled = false;
      if (err && err.data && err.data.engine) U.engine = tidyEngine(err.data.engine);
      msg = { ok: false, html: _esc((err && err.message) || String(err)) };
    }
    draw();
    if (U.engine && U.engine.busy) return refreshEngine();
    if (typeof dawTab === 'function') dawTab();
    return;
  }
  if (t.dataset.teach !== undefined) { teach = t.dataset.teach; _post('/api/setup/daw', { teach_level: teach }).catch(() => {}); step = nextStep(step); msg = null; return draw(); }
  if (t.dataset.daw) { daw = t.dataset.daw; if (daw === 'other') teach = ''; msg = null; _post('/api/setup/daw', { daw, teach_level: teach }).catch(() => {}); step = nextStep(step); return draw(); }
  if (t.dataset.mode) { mode = t.dataset.mode; model = ''; msg = null; tested = ''; step = nextStep(step); return draw(); }
  if (t.dataset.prov) { prov = t.dataset.prov; model = ''; key = ''; msg = null; tested = ''; return draw(); }
  if (t.dataset.extra) {
    if (t.disabled) return;
    t.disabled = true; msg = null;
    try { U.extras = tidyExtras(await _post('/api/setup/extra', { name: t.dataset.extra })); } catch (err) { t.disabled = false; msg = { ok: false, html: _esc((err && err.message) || String(err)) }; }
    draw(); return refreshExtras();
  }
  if (t.dataset.loc) { loc = t.dataset.loc; model = ''; msg = null; tested = ''; return draw(); }
  if (t.dataset.clipick) { cliPick = t.dataset.clipick; msg = null; tested = ''; return draw(); }
  if (t.dataset.agent) { agPick = t.dataset.agent; agSaid = ''; agTest = null; return draw(); }
  const a = t.dataset.su;
  if (a === 'agcopy1' || a === 'agcopy2') {
    const p = _arr(agents).find(x => x.id === agPick) || _obj(_arr(agents)[0]);
    agSaid = await copyText(String((a === 'agcopy1' ? p.text : p.more) || '')) ? 'Copied.' : 'Could not copy. Select the text and copy it.';
    return draw();
  }
  if (a === 'agtest') {
    if (busy) return;
    busy = true; agTest = 'run'; agSaid = ''; draw();
    try { agTest = _obj(await _post('/api/setup/agent/test', {})); } catch (err) { agTest = { ok: false, error: (err && err.message) || String(err) }; }
    busy = false; return draw();
  }
  if (a === 'next') { step = nextStep(step); msg = null; return draw(); }
  if (a === 'back') { step = prevStep(step); msg = null; return draw(); }
  if (busy && (a === 'test' || a === 'cli' || a === 'reaper' || a === 'live')) return;    // the first click is still working
  if (a === 'test') return test();
  if (a === 'cli') {
    busy = true; draw();
    try { cliDone = _obj(await _post('/api/setup/cli', {})); U.cli = cliDone; msg = cliDone.note ? { ok: false, html: _esc(cliDone.note) } : null; } catch (err) { msg = { ok: false, html: _esc(err.message) }; }
    busy = false; return draw();
  }
  if (a === 'reaper') {
    busy = true; draw();
    try { const r = await _post('/api/setup/reaper', {}); U.reaper = _obj(r && r.reaper); msg = null; } catch (err) { msg = { ok: false, html: _esc(err.message) }; }
    busy = false; return draw();
  }
  if (a === 'live') {
    busy = true; draw();
    try { const r = await _post('/api/setup/live', {}); U.live = _obj(r && r.live); liveLog = (r && r.log) || ''; msg = null; } catch (err) { msg = { ok: false, html: _esc(err.message) }; }
    busy = false; return draw();
  }
  if (a === 'close') return (U && U.done) ? close() : finish('skip');
  if (a === 'skip' || a === 'finish') return finish(a);
  if (a === 'scan' || a === 'demo' || a === 'teach' || a === 'can') return finish(a);
  if (a === 'go') return finish('go:' + t.dataset.go);
});
document.addEventListener('keydown', e => {
  if (!document.getElementById('su')) return;
  if (activeStudioDialog()) { yieldToStudioDialog(); return; }
  if (e.key === 'Escape') { e.preventDefault(); finish('skip'); }
  else if (e.key === 'Tab') trap(e);
});

// ---- HypnoMix's own plug-ins (HypnoBass, HypnoMaster, ...): carried inside the app, copied into your plug-in folders only on a click.
// The first-run question (once, after Setup is done) and the same list on Setup -> Extras. Big add-ons are a separate, unticked download.
const PL = { data: null, sel: null, res: null, busy: false, err: '', timer: null, dismissed: false };
function tidyPlugins(p) {
  p = _obj(p); p.plugins = _arr(p.plugins).filter(x => x && x.id).map(x => Object.assign({ supported: true }, x)); p.optional = _arr(p.optional).filter(x => x && x.id).map(x => Object.assign({ supported: true }, x));
  p.where = _obj(p.where); p.job = _obj(p.job); return p;
}
const plSel = () => { const d = PL.data; if (!PL.sel) PL.sel = new Set(d.plugins.filter(x => x.supported && (x.status === 'new' || x.status === 'outdated')).map(x => x.id)); return PL.sel; };
const plMb = n => (Number(n) / 1e9).toFixed(1) + ' GB';
function optionalHtml(o) {
  const j = PL.data.job || {}, mine = j.id === o.id, running = mine && (j.status === 'downloading' || j.status === 'verifying');
  let act;
  if (!o.supported) act = `<span class="small">${_esc(o.unsupported_reason || 'Not available on this computer')}</span>`;
  else if (o.installed) act = '<span class="small">Downloaded.</span>';
  else if (!o.published) act = `<span class="small">${_esc(o.message)}</span>`;
  else if (running) { const pct = j.size ? Math.min(100, Math.floor(100 * j.got / j.size)) : 0;
    act = `<div class="small">${j.status === 'verifying' ? 'Checking the download…' : 'Downloading ' + plMb(j.got) + ' of ' + plMb(j.size)}</div><div class="bar"><i style="width:${pct}%"></i></div><button type="button" class="ghost" data-pl="cancel">Cancel</button> <span class="small">Cancel keeps what is downloaded, and Download carries on from there.</span>`; }
  else act = `<button type="button" class="act" data-pl="download" data-id="${_esc(o.id)}">Download (${_esc(plMb(o.size))})</button>${mine && j.status === 'error' ? `<div class="msg bad" style="margin:4px 0">${_esc(j.error)}</div>` : ''}`;
  return `<div class="cost" style="padding:10px 12px${o.supported ? '' : ';opacity:.55'}"><b>Optional download (${_esc(o.size_text)})</b>: ${_esc(o.name)}
    <p style="margin:4px 0">${_esc(o.description)}</p>${act}</div>`;
}
function pluginsPanel(prompt) {
  const d = PL.data; if (!d || !d.available) return '';
  const sel = plSel(), rows = d.plugins.map(x => {
    const state = x.status === 'current' ? `Installed (version ${_esc(x.installed_version)})` : x.status === 'outdated' ? `Update ${_esc(x.installed_version)} to ${_esc(x.version)}` : x.status === 'newer' ? `A newer one (${_esc(x.installed_version)}) is already installed` : `Version ${_esc(x.version)}`;
    if (!x.supported) return `<label style="display:block;margin:6px 0;opacity:.55"><input type="checkbox" data-pl="pick" data-id="${_esc(x.id)}" disabled> <b>${_esc(x.name)}</b> <span class="small">· ${_esc(x.unsupported_reason || 'Not available on this computer')}</span><br><span class="small">${_esc(x.description)}</span></label>`;
    return `<label style="display:block;margin:6px 0"><input type="checkbox" data-pl="pick" data-id="${_esc(x.id)}" ${sel.has(x.id) ? 'checked' : ''} ${x.status === 'current' || x.status === 'newer' ? 'disabled' : ''}> <b>${_esc(x.name)}</b> <span class="small">· ${state}</span><br><span class="small">${_esc(x.description)}</span></label>`;
  }).join('');
  const r = PL.res, where = Object.values(d.where).map(w => `<code>${_esc(w)}</code>`).join(', ');
  return `<h2>${prompt ? 'Install the HypnoMix plug-ins (recommended)' : 'HypnoMix plug-ins'}</h2>
  <p class="sub">HypnoMix comes with its own plug-ins for your music program. They are copied into your own plug-in folders (${where}), so no password is needed. Anything with the same name that is already there is saved first, never deleted, in <code>~/.hypnomix/plugin-backups</code>.</p>
  <div class="cost" style="padding:10px 12px">${rows}
    <div style="margin-top:8px"><button type="button" class="act" data-pl="all" ${PL.busy ? 'disabled' : ''}>Install all</button>
    <button type="button" class="ghost" data-pl="chosen" ${PL.busy || !sel.size ? 'disabled' : ''}>Install chosen (${sel.size})</button>
    ${prompt ? '<button type="button" class="ghost" data-pl="later">Not now</button>' : ''}</div>
    ${PL.err ? `<div class="msg bad" style="margin:6px 0">${_esc(PL.err)}</div>` : ''}
    ${r ? `<div class="msg ${r.failed.length || r.partial.length ? 'bad' : 'ok'}" style="margin:6px 0">${r.installed.length ? 'Installed ' + _esc(r.installed.join(', ')) + '. ' : ''}${_esc(r.note || '')}${r.failed.map(f => ` ${_esc(f.name)} did not install: ${_esc(f.error)}.`).join('')}${r.partial.map(f => ` ${_esc(f.name)} was only partly installed (${_esc(f.installed_formats.join(', '))} worked; ${_esc(Object.entries(f.failed_formats).map(([k, v]) => k + ': ' + v).join('; '))}). Try Install again.`).join('')}${r.skipped.map(f => ` ${_esc(f.name)} was skipped: ${_esc(f.reason)}`).join('')}</div>` : ''}</div>
  ${d.optional.map(optionalHtml).join('')}`;
}
function plRedraw() {
  const p = document.getElementById('su-plug');
  if (p) p.querySelector('.su-plug-body').innerHTML = pluginsPanel(true);
  else if (document.getElementById('su')) draw();
  clearTimeout(PL.timer); const j = (PL.data && PL.data.job) || {};
  if (j.status === 'downloading' || j.status === 'verifying') PL.timer = setTimeout(plRefresh, 1000);
}
async function plRefresh() { try { PL.data = tidyPlugins(await _get('/api/setup/plugins')); } catch (_) {} plRedraw(); }
function plClose() { const p = document.getElementById('su-plug'); if (p) p.remove(); }
function pluginPrompt() {
  const d = PL.data;
  if (CHAT_GUIDE && typeof WS !== 'undefined' && WS && WS.guiding()) return;      // the guide in the chat asks this itself
  if (!d || !d.prompt_due || PL.dismissed || document.getElementById('su-plug') || document.getElementById('su')) return;
  if (IN_DAW && typeof activeStudioDialog === 'function' && activeStudioDialog()) return;
  const p = document.createElement('div'); p.id = 'su-plug'; p.setAttribute('role', 'dialog'); p.setAttribute('aria-modal', 'true');
  p.innerHTML = '<div class="box"><div class="su-body" style="overflow:auto"><div class="su-plug-body"></div></div></div>';
  document.body.appendChild(p); plRedraw();
}
async function plInstall(ids) {
  PL.busy = true; PL.err = ''; plRedraw();
  try {
    const r = await _post('/api/setup/plugins/install', ids ? { ids } : {});
    PL.res = { installed: _arr(r.installed), failed: _arr(r.failed), partial: _arr(r.partial), skipped: _arr(r.skipped), note: r.note || '' }; PL.data = tidyPlugins(r.state); PL.sel = null;
    if (r.installed && r.installed.length) _post('/api/daw/plugins/check-new', {}).catch(() => {});     // HypnoDAW's own plug-in rescan, when its engine is running
  } catch (err) { PL.err = (err && err.message) || String(err); }
  PL.busy = false; plRedraw();
}
document.addEventListener('change', e => {
  const c = e.target && e.target.closest ? e.target.closest('input[data-pl="pick"]') : null; if (!c) return;
  const s = plSel(); c.checked ? s.add(c.dataset.id) : s.delete(c.dataset.id); plRedraw();
});
document.addEventListener('click', async e => {
  const b = e.target && e.target.closest ? e.target.closest('button[data-pl]') : null; if (!b || b.disabled) return;
  const a = b.dataset.pl;
  if (a === 'all') return plInstall(PL.data.plugins.filter(x => x.supported && (x.status === 'new' || x.status === 'outdated')).map(x => x.id));
  if (a === 'chosen') return plInstall([...plSel()].filter(id => { const x = PL.data.plugins.find(y => y.id === id); return x && x.supported; }));
  if (a === 'later') { PL.dismissed = true; plClose(); _post('/api/setup/plugins/dismiss', {}).catch(() => {}); return; }
  if (a === 'download' || a === 'cancel') {
    try { PL.data = tidyPlugins(await _post(a === 'download' ? '/api/setup/plugins/download' : '/api/setup/plugins/cancel', a === 'download' ? { id: b.dataset.id } : {})); PL.err = ''; }
    catch (err) { PL.err = (err && err.message) || String(err); }
    plRedraw();
  }
});
track(open(false), false);
})();
