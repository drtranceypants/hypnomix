/* HypnoMix · Whole-song A | B in Arrange (HX.abSwitch).
   After Review's Apply All, the new snapshot holds a muted "<track> (A)" twin (the original) of every track the fixes
   changed (hypnomix/project/ardour_ab.py; pairs from GET /api/dawreview/ab-pairs). B = your tracks with the fixes,
   A = the twins. Switching mutes one side and unmutes the other over the engine (track_set_mute) and hides the other
   side's lanes and strips in the page: no stop, no reload, works while playing. Your own mutes and solos on the B
   tracks are remembered and put back. */
(function () {
  'use strict';

  const HX = window.HX || (window.HX = {});
  const TIP = 'A = your original mix, B = with the fixes. Switch any time, even while it plays. · ⌥⇧`';
  const st = { pairs: [], side: 'B', saved: {}, path: '' };

  const S = () => HX.S || (HX.store && HX.store.S) || {};
  const tracks = () => ((S().session && S().session.tracks) || []);
  const byName = (n) => tracks().find((t) => t && t.name === n);

  function resolved() {
    return st.pairs.map((p) => ({ b: byName(p.b_name), a: byName(p.a_name), p })).filter((x) => x.a && x.b);
  }
  const aIds = () => new Set(resolved().map((x) => x.a.id));
  const bIds = () => new Set(resolved().map((x) => x.b.id));

  /* true when this track should not show: the A twins in B, nothing in A (the B tracks that have a twin are hidden) */
  function hiddenByAB(t) {
    if (!t || !st.pairs.length) return false;
    if (st.side === 'B') return aIds().has(t.id);
    return bIds().has(t.id);
  }

  const prevFilter = HX.trackMatchesFilter;
  HX.trackMatchesFilter = function (t) {
    if (hiddenByAB(t)) return false;
    return prevFilter ? prevFilter(t) : true;
  };

  async function engine(tool, args) {
    if (!HX.mcp || !HX.mcp.connected || !(HX.mcp.has ? HX.mcp.has(tool) : true)) return;
    await HX.mcp.call(tool, args, { quiet: true });
  }

  async function setMute(t, v) {
    t.mute = !!v;
    await engine('track_set_mute', { id: String(t.id), value: !!v });
    if (HX.emit) HX.emit('param', { trackId: t.id, param: 'mute', value: !!v });
  }
  async function setSolo(t, v) {
    t.solo = !!v;
    await engine('track_set_solo', { id: String(t.id), value: !!v });
    if (HX.emit) HX.emit('param', { trackId: t.id, param: 'solo', value: !!v });
  }

  function refresh() {
    syncButton();
    if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.mountMixer && S().ui && S().ui.view === 'mixer') HX.mountMixer();
  }

  /* side: 'A' or 'B'. Resolves when the engine has the new mutes (they are all sent at once). */
  async function set(side) {
    side = side === 'A' ? 'A' : 'B';
    const pairs = resolved();
    if (!pairs.length || side === st.side) return st.side;
    const jobs = [];
    if (side === 'A') {
      pairs.forEach(({ a, b }) => {
        st.saved[b.id] = { mute: !!b.mute, solo: !!b.solo };
        jobs.push(setMute(b, true));
        if (b.solo) { jobs.push(setSolo(b, false)); jobs.push(setSolo(a, true)); }
        jobs.push(setMute(a, false));
      });
    } else {
      pairs.forEach(({ a, b }) => {
        const was = st.saved[b.id] || { mute: false, solo: false };
        jobs.push(setMute(a, true));
        if (a.solo) jobs.push(setSolo(a, false));
        if (was.solo) jobs.push(setSolo(b, true));
        jobs.push(setMute(b, was.mute));
      });
      st.saved = {};
    }
    st.side = side;
    refresh();
    try { await Promise.all(jobs); } catch (e) { if (HX.toast) HX.toast('A | B: ' + (e && e.message ? e.message : e), 4000); }
    if (HX.toast) HX.toast(side === 'A' ? 'A: your original mix' : 'B: with the fixes', 1500);
    return st.side;
  }
  const toggle = () => set(st.side === 'A' ? 'B' : 'A');

  function syncButton() {
    const b = HX.$ ? HX.$('#abSwitchBtn') : null;
    if (!b) return;
    const has = resolved().length > 0;
    b.hidden = !has;
    if (b.toggleAttribute) b.toggleAttribute('inert', !has);
    b.textContent = 'A | B: ' + st.side;
    b.setAttribute('aria-pressed', String(st.side === 'A'));
    b.setAttribute('title', TIP);
    if (b.classList) b.classList.toggle('on', st.side === 'A');
  }

  async function load() {
    const path = (S().session && S().session.path) || HX.engineSessionPath || '';
    st.pairs = []; st.side = 'B'; st.saved = {}; st.path = path;
    if (path && /\.ardour$/i.test(path) && HX.api && HX.api.get) {
      try {
        const r = await HX.api.get('/api/dawreview/ab-pairs?path=' + encodeURIComponent(path));
        st.pairs = (r && Array.isArray(r.pairs)) ? r.pairs : [];
      } catch (e) { st.pairs = []; }
    }
    /* a session that was saved on the A side opens on B: make sure every twin is muted */
    const jobs = [];
    resolved().forEach(({ a }) => { if (!a.mute) jobs.push(setMute(a, true)); });
    if (jobs.length) { try { await Promise.all(jobs); } catch (e) { /* the button still works */ } }
    refresh();
  }

  if (HX.on) HX.on('session', () => { const p = (S().session && S().session.path) || ''; if (p !== st.path) load(); else syncButton(); });
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('keydown', (e) => {
      if (!(e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'Backquote')) return;
      if (HX.modalOpen() || (HX.noEngineScreen && HX.noEngineScreen())) return;
      const t = e.target;
      if (t && (/^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '') || t.isContentEditable)) return;
      if (!resolved().length) return;
      e.preventDefault();
      toggle();
    });
  }

  HX.abSwitch = { state: st, set, toggle, load, hiddenByAB, syncButton, TIP };
})();
