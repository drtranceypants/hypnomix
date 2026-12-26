/* HypnoMix · take lanes under a track, and comping from them (Live's take lanes, on the engine's take playlists).

   On the engine a track's takes are its playlists named "<track>.take N" (take_list); the track plays its comp
   (its active playlist). Each take is a lane under the track (the T button on the track header shows or hides
   them). Drag across a take lane to comp that range onto the comp: one `comp_range` call, ONE engine undo step
   ("comp range"), with a 10 ms crossfade centred on each join. By keyboard: the Comp button on a take's header asks
   for the bars (the loop range to start with) and makes the same comp. The parts of a take the comp plays are lit.
   The comp's regions stay ordinary regions: every fix afterwards is a clip edit on them.

   With the mock session a vocal track gets three invented takes and the comp is done locally.
   Hooks: arrange.js (rows, headers, the T button, drawing and the pointer), store.js (HX.findClip also finds take
   regions, so their peaks load), regions.js (HX.loadClipPeaks). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const LANE_H = 40, XFADE_MS = 10;

  const T = (HX.takes = {
    data: {},              // trackId → { compId, compName, takes: [{ id, name, n, clips: [clip], used: [[b0, b1]] }] }
    drag: null,            // { trackId, takeId, b0, b1 } while a range is being dragged
    focused: null,         // { trackId, takeId } for ↑/↓ cycle & Enter promote
    audition: null,        // { trackId, takeId } when auditioning a single take lane
    XFADE_MS,
  });

  /* which tracks show their takes: remembered per session in this browser (a convenience only) */
  const KEY = 'hx.takes.shown';
  const shownMemo = (() => { try { return JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) { return {}; } })();
  const memoKey = (t) => (S.session ? S.session.name : '') + '|' + t.id;
  T.shown = (t) => !!(t && t.showTakes);
  function setShown(t, on) {
    t.showTakes = on;
    shownMemo[memoKey(t)] = on;
    try { localStorage.setItem(KEY, JSON.stringify(shownMemo)); } catch (e) {}
    HX.renderArrangeHeaders && HX.renderArrangeHeaders();
  }

  const spb = () => (S.session.sampleRate * 60) / S.session.tempo;

  /* ── arrange.js hooks ── */
  T.rows = function (t, y) {
    const d = T.data[t.id];
    if (!d || !T.shown(t)) return [];
    return d.takes.map((k, i) => ({ t, y: y + i * LANE_H, hgt: LANE_H, lane: true, take: k }));
  };
  T.count = (t) => { const d = T.data[t.id]; return d ? d.takes.length : 0; };

  T.toggle = function (t) {
    const n = T.count(t);
    if (!n || t.isReturn || t.isMaster) return null;
    const b = h('button.tog.tk', { 'data-info': (T.shown(t) ? 'Hide' : 'Show') + ' the ' + n + ' take lane' + (n > 1 ? 's' : '') + ' of ' + t.name + ' · drag across a take to comp that range',
      title: 'Takes', 'aria-label': 'Takes', onclick: (e) => { e.stopPropagation(); setShown(t, !T.shown(t)); } }, 'T');
    b.classList.toggle('on', T.shown(t));
    b.setAttribute('aria-label', 'Take lanes of ' + t.name);
    b.setAttribute('aria-pressed', String(T.shown(t)));
    return b;
  };

  /* the parts of a take the comp plays: from the engine's regions (same file, same alignment), or on the mock
     the comp clips that came from this take */
  const spans = (t, k) => (HX.mcp.connected ? k.used : t.clips.filter((c) => c.take === k.n).map((c) => [c.start, c.start + c.len]));

  T.toggleAll = function (trackOrAll) {
    if (!S.session || !Array.isArray(S.session.tracks)) return false;
    const t = trackOrAll || (HX.track && HX.track(S.ui.trackId));
    if (t && T.count(t) > 0) {
      setShown(t, !T.shown(t));
      HX.toast && HX.toast((T.shown(t) ? 'Showing' : 'Hid') + ' take lanes for ' + t.name);
      return true;
    }
    const withTakes = S.session.tracks.filter((tr) => T.count(tr) > 0);
    if (!withTakes.length) {
      HX.toast && HX.toast('No tracks with take lanes yet (press ⇧⌥⌘T to insert an empty take lane)');
      return false;
    }
    const anyHidden = withTakes.some((tr) => !T.shown(tr));
    withTakes.forEach((tr) => setShown(tr, anyHidden));
    HX.toast && HX.toast(anyHidden ? 'Showing all take lanes' : 'Hid all take lanes');
    return true;
  };

  T.insertEmptyLane = function (trackOrId) {
    const t = (typeof trackOrId === 'string' ? (HX.track && HX.track(trackOrId)) : trackOrId) || (HX.track && HX.track(S.ui.trackId));
    if (!t || t.isMaster || t.isReturn) {
      HX.toast && HX.toast('Select an audio or MIDI track to insert an empty take lane');
      return null;
    }
    if (!T.data[t.id]) T.data[t.id] = { compId: 'comp-' + t.id, compName: t.name, takes: [] };
    const takes = T.data[t.id].takes;
    const nextN = takes.reduce((m, x) => Math.max(m, Number(x.n) || 0), 0) + 1;
    const lane = {
      id: 'take-' + t.id + '-' + Date.now().toString(36) + '-' + nextN,
      name: t.name + '.take ' + nextN,
      n: nextN,
      clips: [],
      used: [],
    };
    takes.push(lane);
    T.focused = { trackId: t.id, takeId: lane.id };
    setShown(t, true);
    if (HX.arrange) HX.arrange.dirty = true;
    HX.toast && HX.toast('Inserted empty Take ' + nextN + ' on ' + t.name);
    return lane;
  };

  T.renameLane = function (t, k, newName) {
    if (!t || !k) return false;
    const apply = (ans) => {
      if (!ans || !ans.trim()) return false;
      k.name = ans.trim();
      HX.renderArrangeHeaders && HX.renderArrangeHeaders();
      if (HX.arrange) HX.arrange.dirty = true;
      return true;
    };
    if (newName != null) return apply(String(newName));
    if (typeof HX.promptDialog === 'function') {
      HX.promptDialog({ title: 'Rename Take Lane', label: 'Take lane name:', value: k.name || ('Take ' + k.n), confirmLabel: 'Rename' }).then((ans) => { if (ans != null) apply(ans); });
      return true;
    }
    const ans = typeof prompt === 'function' ? prompt('Rename Take Lane:', k.name || ('Take ' + k.n)) : null;
    return apply(ans);
  };

  T.duplicateLane = function (t, k) {
    if (!t || !k || !T.data[t.id]) return null;
    const takes = T.data[t.id].takes;
    const nextN = takes.reduce((m, x) => Math.max(m, Number(x.n) || 0), 0) + 1;
    const dup = {
      id: 'take-' + t.id + '-dup-' + Date.now().toString(36),
      name: (k.name || ('Take ' + k.n)) + ' (Copy)',
      n: nextN,
      clips: (k.clips || []).map((c, ci) => Object.assign({}, c, { id: c.id + '_dup' + nextN + '_' + ci, real: false })),
      used: [],
    };
    const ix = takes.indexOf(k);
    takes.splice(ix >= 0 ? ix + 1 : takes.length, 0, dup);
    T.focused = { trackId: t.id, takeId: dup.id };
    HX.renderArrangeHeaders && HX.renderArrangeHeaders();
    if (HX.arrange) HX.arrange.dirty = true;
    HX.toast && HX.toast('Duplicated take lane → Take ' + nextN);
    return dup;
  };

  T.deleteLane = function (t, k) {
    if (!t || !k || !T.data[t.id]) return false;
    const takes = T.data[t.id].takes;
    const ix = takes.indexOf(k);
    if (ix < 0) return false;
    takes.splice(ix, 1);
    if (T.focused && T.focused.takeId === k.id) T.focused = null;
    if (T.audition && T.audition.takeId === k.id) T.audition = null;
    HX.renderArrangeHeaders && HX.renderArrangeHeaders();
    if (HX.arrange) HX.arrange.dirty = true;
    HX.toast && HX.toast('Deleted ' + (k.name || ('Take ' + k.n)));
    return true;
  };

  T.toggleAudition = function (t, k) {
    if (!t || !k) return false;
    const same = !!(T.audition && T.audition.trackId === t.id && T.audition.takeId === k.id);
    if (same) {
      T.audition = null;
      HX.toast && HX.toast('Take audition off (' + t.name + ' playing comp)');
    } else {
      T.audition = { trackId: t.id, takeId: k.id };
      T.focused = { trackId: t.id, takeId: k.id };
      HX.toast && HX.toast('Auditioning Take ' + k.n + ' on ' + t.name);
    }
    HX.renderArrangeHeaders && HX.renderArrangeHeaders();
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.emit) HX.emit('take-audition', T.audition);
    return !!T.audition;
  };

  T.promoteFocused = function () {
    if (!T.focused) return null;
    const t = HX.track && HX.track(T.focused.trackId);
    const d = t && T.data[t.id];
    const k = d && d.takes.find((x) => x.id === T.focused.takeId);
    if (!t || !k) return null;
    const ts = S.ui && S.ui.timeSel && S.ui.timeSel.end > S.ui.timeSel.start + 1e-6 ? S.ui.timeSel : null;
    const L = S.session && S.session.loop && S.session.loop.end > S.session.loop.start ? S.session.loop : null;
    const here = ts || L ? 0 : Math.floor(barOf(HX.pos ? HX.pos() : 0));
    const a = ts ? ts.start : (L ? L.start : barAt(here));
    const b = ts ? ts.end : (L ? L.end : barAt(here + 1));
    return T.comp(t, k, a, b);
  };

  T.cycleFocused = function (dir) {
    const t = HX.track && HX.track((T.focused && T.focused.trackId) || S.ui.trackId);
    if (!t || !T.shown(t) || !T.data[t.id] || !T.data[t.id].takes.length) return null;
    const takes = T.data[t.id].takes;
    const curIdx = T.focused ? takes.findIndex((x) => x.id === T.focused.takeId) : -1;
    const nextIdx = (curIdx + (dir > 0 ? 1 : -1) + takes.length) % takes.length;
    const next = takes[nextIdx];
    T.focused = { trackId: t.id, takeId: next.id };
    HX.renderArrangeHeaders && HX.renderArrangeHeaders();
    if (HX.arrange) HX.arrange.dirty = true;
    return next;
  };

  T.headers = function (t) {
    return T.rows(t, 0).map((r) => {
      const k = r.take;
      const inComp = spans(t, k).length > 0;
      const isFocused = !!(T.focused && T.focused.trackId === t.id && T.focused.takeId === k.id);
      const isAud = !!(T.audition && T.audition.trackId === t.id && T.audition.takeId === k.id);
      const audBtn = h('button.take-aud' + (isAud ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(isAud),
        'aria-label': (isAud ? 'Stop auditioning ' : 'Audition ') + 'Take ' + k.n,
        title: isAud ? 'Stop Take Lane Audition' : 'Audition Take Lane (speaker)',
        onpointerdown: (e) => e.stopPropagation(),
        onclick: (e) => { e.stopPropagation(); T.toggleAudition(t, k); },
      }, '🔊');
      const comp = h('button.take-comp', { type: 'button', 'aria-label': 'Comp from take ' + k.n + ' of ' + t.name + ': choose the bars',
        'data-info': 'Comp from take ' + k.n + ' by keyboard: asks for the bars (the loop range to start with), the same as a drag across the lane',
        onpointerdown: (e) => e.stopPropagation(), onclick: (e) => { e.stopPropagation(); T.compAsk(t, k); } }, 'Comp');
      const rowEl = h('div.th.take' + (isFocused ? '.sel' : '') + (isAud ? '.auditioning' : ''), { style: { height: LANE_H + 'px' }, role: 'group', 'aria-label': 'Take ' + k.n + ' of ' + t.name + (inComp ? ', in the comp' : ''), 'data-hk': 'take:' + t.id + ':' + k.id,
        'data-info': k.name + ' · drag across this lane to comp that range onto ' + t.name + ' (one undo step, ' + XFADE_MS + ' ms crossfades), ↑/↓ cycle, Enter promote, or right-click for lane options',
        onpointerdown: () => { T.focused = { trackId: t.id, takeId: k.id }; HX.select(t.id); } },
        h('i.chip', { style: { background: t.color, opacity: isAud ? 1 : 0.45 } }),
        h('div.th-name', null, h('b', null, k.name && !/\.take \d+$/.test(k.name) ? k.name : ('Take ' + k.n)), h('small', null, k.clips.length + ' clip' + (k.clips.length === 1 ? '' : 's') + (inComp ? ' · in the comp' : '') + (isAud ? ' · Audition' : ''))),
        audBtn,
        comp);
      rowEl.addEventListener('contextmenu', (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        if (!HX.openContextMenu) return;
        HX.openContextMenu(ev.clientX, ev.clientY, [
          { header: k.name || ('Take ' + k.n) },
          { label: isAud ? 'Stop Auditioning Take' : 'Audition Take Lane', checked: isAud, run: () => T.toggleAudition(t, k) },
          { label: 'Promote Selection to Comp', kbd: 'Enter', run: () => { T.focused = { trackId: t.id, takeId: k.id }; T.promoteFocused(); } },
          { sep: true },
          { label: 'Insert Empty Take Lane', kbd: '⇧⌥⌘T', run: () => T.insertEmptyLane(t) },
          { label: 'Rename Take Lane…', run: () => T.renameLane(t, k) },
          { label: 'Duplicate Take Lane', run: () => T.duplicateLane(t, k) },
          { label: 'Delete Take Lane', danger: true, run: () => T.deleteLane(t, k) },
        ], 'Take lane actions');
      });
      return rowEl;
    });
  };

  T.drawLane = function (ctx, r, g) {
    const { X, w, colors, drawClip } = g;
    const k = r.take;
    ctx.fillStyle = colors.light ? 'rgba(0,0,0,.03)' : 'rgba(0,0,0,.18)';
    ctx.fillRect(0, r.y, w, r.hgt);
    /* what the comp plays from this take */
    ctx.fillStyle = colors['--acc-2'];
    for (const [b0, b1] of spans(r.t, k)) { const x0 = X(b0), x1 = X(b1); if (x1 >= 0 && x0 <= w) ctx.fillRect(x0, r.y, x1 - x0, r.hgt); }
    ctx.globalAlpha = 0.75;
    for (const c of k.clips) {
      const x0 = X(c.start), x1 = X(c.start + c.len);
      if (x1 < 0 || x0 > w) continue;
      drawClip(ctx, r.t, c, x0, r.y + 1, x1 - x0, r.hgt - 2);
    }
    ctx.globalAlpha = 1;
    const d = T.drag;
    if (d && d.trackId === r.t.id && d.takeId === k.id) {
      const a = Math.min(d.b0, d.b1), b = Math.max(d.b0, d.b1);
      ctx.fillStyle = colors['--acc']; ctx.globalAlpha = 0.28;
      ctx.fillRect(X(a), r.y, (b - a) * S.ui.zoom, r.hgt); ctx.globalAlpha = 1;
      ctx.fillRect(Math.round(X(a)), r.y, 1, r.hgt); ctx.fillRect(Math.round(X(b)), r.y, 1, r.hgt);
    }
    ctx.fillStyle = colors['--line']; ctx.fillRect(0, r.y + r.hgt - 1, w, 1);
  };

  T.info = (hit) => hit.row.take.name + ' · drag across it to comp that range onto ' + hit.row.t.name + ' (⌘ = no snap) · one undo step';

  /* the shortest comp: room for both crossfades, in beats (a tempo not read yet counts as 120: never NaN, so a click
     is never taken for a zero-length comp) */
  /* bars as the ruler counts them (js/tempogrid.js) */
  const barOf = (beats) => Math.round((HX.barOf ? HX.barOf(beats) : beats / 4 + 1) * 1000) / 1000;
  const barAt = (bar) => (HX.barStart ? HX.barStart(bar) : (bar - 1) * 4);
  const minCompBeats = () => {
    const bpm = Number(S.session && S.session.tempo);
    return ((2 * XFADE_MS) / 1000) * ((Number.isFinite(bpm) && bpm > 0 ? bpm : 120) / 60);
  };

  /* drag across a take lane → comp [b0, b1) */
  T.pointerDown = function (e, hit, g) {
    const { rect, B, snap, lanesWrap } = g;
    const t = hit.row.t, k = hit.row.take;
    HX.select(t.id);
    const sn = (b, ev) => (ev.metaKey || ev.ctrlKey || ev.altKey ? b : snap(b));
    const b0 = Math.max(0, sn(hit.beat, e));
    T.drag = { trackId: t.id, takeId: k.id, b0, b1: b0 };
    lanesWrap.setPointerCapture(e.pointerId);
    /* the session can be read again mid-drag (a group made, an engine restart): the drag is then dropped, quietly */
    const mv = (ev) => { if (!T.drag) return; T.drag.b1 = Math.max(0, sn(B(ev.clientX - rect.left), ev)); HX.arrange.dirty = true; };
    const up = () => {
      lanesWrap.removeEventListener('pointermove', mv); lanesWrap.removeEventListener('pointerup', up); lanesWrap.removeEventListener('pointercancel', up);
      const d = T.drag; T.drag = null; HX.arrange.dirty = true;
      if (!d) return;
      const a = Math.min(d.b0, d.b1), b = Math.max(d.b0, d.b1);
      if (b - a < minCompBeats()) return HX.locate(a);   // a click: the playhead
      T.comp(t, k, a, b);
    };
    lanesWrap.addEventListener('pointermove', mv); lanesWrap.addEventListener('pointerup', up); lanesWrap.addEventListener('pointercancel', up);
  };

  /* the keyboard's way to comp: the bars in a dialog (from the loop range, else four bars from the playhead) */
  T.compAsk = async function (t, k) {
    const L = S.session.loop || {};
    const has = L.end > L.start;
    const here = has ? 0 : Math.floor(barOf(HX.pos()));
    const a0 = has ? L.start : barAt(here), b0 = has ? L.end : barAt(here + 4);
    const from = h('input.take-bar', { type: 'number', min: '1', step: 'any', value: String(barOf(a0)), 'aria-label': 'From bar' });
    const to = h('input.take-bar', { type: 'number', min: '1', step: 'any', value: String(barOf(b0)), 'aria-label': 'Up to bar' });
    const body = h('div.take-form', null, h('label', null, 'From bar ', from), h('label', null, ' up to bar ', to),
      h('small', null, 'Take ' + k.n + ' plays there on ' + t.name + ', with a ' + XFADE_MS + ' ms crossfade at each end; the rest of the comp stays. One undo step (⌘Z).'));
    const yes = await HX.dialog({ title: 'Comp from take ' + k.n, body, cancel: false, buttons: [{ label: 'Cancel', value: false, focus: true }, { label: 'Comp', value: true, kind: 'primary' }] });
    if (!yes) return null;
    const from1 = parseFloat(from.value), to1 = parseFloat(to.value);
    const a = from1 >= 1 ? barAt(from1) : NaN, b = to1 >= 1 ? barAt(to1) : NaN;
    if (!isFinite(a) || !isFinite(b) || a < 0 || b - a < minCompBeats()) { HX.toast('Not comped: give a start bar and a later end bar', 3600); return null; }
    return T.comp(t, k, a, b);
  };

  T.comp = function (t, k, a, b) {
    const clips = (k && k.clips) || [];
    if (!clips.some((c) => c.start < b && c.start + c.len > a)) { HX.toast('Nothing to comp there'); return null; }
    const targets = [t];
    if (HX.linkedTracks && typeof HX.linkedTracks.groupTracks === 'function') {
      HX.linkedTracks.groupTracks(t.id).forEach((lt) => {
        if (lt && lt.id !== t.id && T.data[lt.id]) targets.push(lt);
      });
    }
    const ops = [];
    for (const tr of targets) {
      const tk = tr.id === t.id
        ? k
        : ((T.data[tr.id] && T.data[tr.id].takes) || []).find((x) => x.n === k.n);
      if (!tk) continue;
      const before = tr.clips.map((c) => Object.assign({}, c));
      ops.push({ trackId: tr.id, param: 'takeComp', key: tk.id, before, after: { take: tk.n, takeId: tk.id, start: a, end: b } });
    }
    if (!ops.length) return null;
    const label = ops.length > 1
      ? ('Comp ' + HX.bbtStr(a) + '–' + HX.bbtStr(b) + ' from take ' + k.n + ' (' + ops.length + ' linked tracks)')
      : ('Comp ' + HX.bbtStr(a) + '–' + HX.bbtStr(b) + ' from take ' + k.n + ' of ' + t.name);
    return HX.commit(label, ops);
  };

  /* ── the op (store.js's op path; regions.js's engine undo) ── */
  const H = (HX.opHandlers = HX.opHandlers || {});
  H.takeComp = {
    undo: 'comp range',
    get: (op) => { const t = HX.track(op.trackId); return t && t.clips.map((c) => Object.assign({}, c)); },
    apply(op, v) {
      const t = HX.track(op.trackId); if (!t || !v) return;
      if (Array.isArray(v)) { t.clips = v.map((c) => Object.assign({}, c)); HX.arrange.dirty = true; return; }   // the mock's undo
      if (HX.mcp.connected) return;            // the engine does it; its regions are read back (refreshRegions)
      mockComp(t, v);
    },
    call: (op, v) => {
      if (Array.isArray(v)) return null;
      const t = HX.track(op.trackId);
      const xfade = (t && t.kind === 'midi') ? 0 : XFADE_MS;
      return {
        tool: 'comp_range',
        args: { track_id: op.trackId, take: v.take, start_sample: HX.beatsToSamples(v.start), end_sample: HX.beatsToSamples(v.end), xfade_ms: xfade },
      };
    },
  };

  /* the mock: the same edit as the engine's comp_range, in beats (audio & MIDI tracks) */
  function mockComp(t, v) {
    const k = (T.data[t.id] || { takes: [] }).takes.find((x) => x.id === v.takeId); if (!k) return;
    const isMidi = t.kind === 'midi';
    const x = isMidi ? 0 : (XFADE_MS / 1000) * (S.session.tempo / 60), hf = x / 2;
    const sf = isMidi ? 0 : (64 / (S.session.sampleRate || 48000) * (S.session.tempo / 60));   // the engine's short fade (64 samples)
    const s = v.start, e = v.end, zl = Math.max(0, s - hf), zr = e + hf;
    const out = [];
    let n = 0;
    for (const c of t.clips) {
      const p = c.start, q = c.start + c.len;
      if (q <= s || p >= e) { out.push(c); continue; }
      // kept parts run on 64 samples past the far side of the join, under the take (as comp_range does)
      if (p + sf < zl) {
        const leftLen = Math.min(q, s + hf + sf) - p;
        const leftNotes = isMidi && Array.isArray(c.notes)
          ? c.notes.filter((nt) => nt.t < leftLen).map((nt) => Object.assign({}, nt, { len: Math.min(nt.len, Math.max(1 / 64, leftLen - nt.t)) }))
          : c.notes;
        out.push(Object.assign({}, c, { len: leftLen, fadeOut: isMidi ? 0 : sf, notes: leftNotes }));
      }
      if (q - sf > zr) {
        const np = Math.max(p, e - hf - sf);
        const shift = np - p;
        const rightLen = q - np;
        const rightNotes = isMidi && Array.isArray(c.notes)
          ? c.notes.filter((nt) => nt.t + nt.len > shift).map((nt) => {
            const nt0 = Math.max(0, nt.t - shift);
            const nt1 = Math.min(rightLen, nt.t + nt.len - shift);
            return Object.assign({}, nt, { t: nt0, len: Math.max(1 / 64, nt1 - nt0) });
          })
          : c.notes;
        out.push(Object.assign({}, c, { id: c.id + '.r' + (++n), start: np, len: rightLen, offs: (c.offs || 0) + shift, fadeIn: isMidi ? 0 : sf, notes: rightNotes }));
      }
    }
    for (const c of k.clips) {
      const a = Math.max(c.start, zl), b = Math.min(c.start + c.len, zr);
      if (b <= a) continue;
      const shift = a - c.start;
      const segLen = b - a;
      const segNotes = isMidi && Array.isArray(c.notes)
        ? c.notes.filter((nt) => nt.t + nt.len > shift && nt.t < shift + segLen).map((nt) => {
          const nt0 = Math.max(0, nt.t - shift);
          const nt1 = Math.min(segLen, nt.t + nt.len - shift);
          return Object.assign({}, nt, { t: nt0, len: Math.max(1 / 64, nt1 - nt0) });
        })
        : c.notes;
      out.push(Object.assign({}, c, { id: c.id + '.c' + Date.now().toString(36) + (++n), start: a, len: segLen, offs: (c.offs || 0) + shift,
        fadeIn: isMidi ? 0 : (a === zl ? x : c.fadeIn), fadeOut: isMidi ? 0 : (b === zr ? x : c.fadeOut), notes: segNotes, real: false, take: k.n }));
    }
    t.clips = out;
    HX.arrange.dirty = true;
  }

  /* ── reading the takes ── */
  function used(comp, takeRegs, sr) {
    /* a comp region plays this take where it uses the same file at the same alignment */
    const spans = [];
    for (const c of comp) for (const r of takeRegs) {
      if (!c.sourceName || c.sourceName !== r.sourceName || c.positionSamples - c.startSamples !== r.positionSamples - r.startSamples) continue;
      const a = Math.max(c.positionSamples, r.positionSamples), b = Math.min(c.positionSamples + c.lengthSamples, r.positionSamples + r.lengthSamples);
      if (b > a) spans.push([a / spb(), b / spb()]);
    }
    return spans;
  }
  T.load = async function (trackIds) {
    if (!HX.mcp.connected || !HX.mcp.has('take_list')) return;
    const sr = S.session.sampleRate, bpm = S.session.tempo;
    let changed = false;
    for (const id of trackIds) {
      /* Ableton Live 12 parity: both Audio AND MIDI tracks support Take Lanes & comp_range */
      const t = HX.track(id); if (!t || !t.real || (t.kind !== 'audio' && t.kind !== 'midi') || t.isReturn || t.isMaster) continue;
      let r;
      try { r = await HX.mcp.call('take_list', { track_id: id, include_regions: true }, { quiet: true }); } catch (e) { continue; }
      if (!r || typeof r !== 'object') continue;   /* an empty reply: keep what we had (r.comp threw and stopped every later track) */
      const old = T.data[id];
      const comp = (r.comp && r.comp.regions) || [];
      const takes = (r.takes || []).map((p) => {
        const prev = old && old.takes.find((x) => x.id === p.id);
        const clips = (p.regions || []).map((g) => {
          const o = prev && prev.clips.find((c) => c.id === g.id && c.lenS === g.lengthSamples);
          if (o) return Object.assign(o, { start: g.positionSamples / spb(), pos: g.positionSamples });
          const c = HX.regionToClip({
            regionId: g.id, name: g.name, startSample: g.positionSamples, lengthSamples: g.lengthSamples,
            muted: g.muted, type: g.type || (t.kind === 'midi' ? 'midi' : 'audio'),
          }, sr, bpm);
          c.gainDb = typeof g.gainDb === 'number' ? Math.round(g.gainDb * 100) / 100 : 0; c.gainKnown = true;
          c.fadeIn = t.kind === 'midi' ? 0 : (g.fadeInSamples || 64) / spb();
          c.fadeOut = t.kind === 'midi' ? 0 : (g.fadeOutSamples || 64) / spb();
          c.fadesKnown = true;
          c.takeLane = true;
          return c;
        });
        return { id: p.id, name: p.name, n: p.take, clips, used: used(comp, p.regions || [], sr) };
      });
      T.data[id] = { compId: r.comp && r.comp.id, compName: r.comp && r.comp.name, takes };
      if (shownMemo[memoKey(t)] !== undefined) t.showTakes = !!shownMemo[memoKey(t)];
      takes.forEach((k) => k.clips.forEach((c) => {
        if (c.kind === 'midi' && HX.loadClipNotes) HX.loadClipNotes(c);
        else if (c.loading && HX.loadClipPeaks) HX.loadClipPeaks(c);
      }));
      changed = true;
    }
    if (changed) { HX.renderArrangeHeaders && HX.renderArrangeHeaders(); HX.arrange.dirty = true; }
  };

  /* HX.findClip falls back to this (store.js), so a take's peaks load and draw like any region's */
  T.findClip = function (id) {
    for (const tid in T.data) {
      const t = HX.track(tid); if (!t) continue;
      for (const k of T.data[tid].takes) { const c = k.clips.find((c) => c.id === id); if (c) return { track: t, clip: c, take: k }; }
    }
    return null;
  };

  /* the mock: three takes of the first vocal track, plus MIDI take lanes on the first MIDI track with clips */
  function mockTakes() {
    const t = S.session.tracks.find((x) => x.role === 'vocal' && x.clips.length);
    if (t) {
      const takes = [1, 2, 3].map((n) => ({
        id: 'mock-take-' + n, name: t.name + '.take ' + n, n, used: [],
        clips: t.clips.map((c) => {
          const p = c.peaks ? Float32Array.from(c.peaks, (v, i) => Math.min(1, v * (0.85 + 0.1 * n) * (1 + 0.12 * Math.sin(i * 0.07 * n)))) : c.peaks;
          return Object.assign({}, c, { id: c.id + '-take' + n, peaks: p, real: false, takeLane: true });
        }),
      }));
      t.clips.forEach((c) => { if (c.take == null) c.take = 1; });   // the mock's comp starts as take 1
      T.data[t.id] = { compId: 'mock-comp', compName: t.name, takes };
    }
    const mt = S.session.tracks.find((x) => x.kind === 'midi' && x.clips && x.clips.length);
    if (mt) {
      const mtakes = [1, 2].map((n) => ({
        id: 'mock-midi-take-' + mt.id + '-' + n, name: mt.name + '.take ' + n, n, used: [],
        clips: mt.clips.map((c) => {
          const notes = Array.isArray(c.notes)
            ? c.notes.map((nt) => Object.assign({}, nt, { vel: Math.max(20, Math.min(127, Math.round((nt.vel || 90) + (n === 2 ? 12 : 0)))) }))
            : [];
          return Object.assign({}, c, { id: c.id + '-take' + n, notes, real: false, takeLane: true });
        }),
      }));
      mt.clips.forEach((c) => { if (c.take == null) c.take = 1; });
      T.data[mt.id] = { compId: 'mock-midi-comp-' + mt.id, compName: mt.name, takes: mtakes };
    }
  }

  HX.on('session', () => {
    T.data = {}; T.drag = null;
    if (!S.session) return;
    S.session.tracks.forEach((t) => { if (shownMemo[memoKey(t)] !== undefined) t.showTakes = !!shownMemo[memoKey(t)]; });
    if (HX.mcp.connected) T.load(S.session.tracks.map((t) => t.id)).catch((e) => HX.log('err', 'take_list · ' + e.message));
    else { mockTakes(); HX.renderArrangeHeaders && HX.renderArrangeHeaders(); }
  });
  /* the mock's comp changed (a comp, an undo): the lane headers say again which takes it plays */
  HX.on('history', () => { if (!HX.mcp.connected && S.session && S.session.tracks.some(T.shown)) HX.renderArrangeHeaders && HX.renderArrangeHeaders(); });
  /* the comp changed (a comp, an edit, an undo): which parts of each take it plays */
  HX.on('regions', (ids) => { if (HX.mcp.connected && Array.isArray(ids)) T.load([...new Set(ids)]).catch(() => {}); });

  /* Ableton Live 12 Take Lane keyboard shortcuts: ⌥⌘U toggle take lanes, ⇧⌥⌘T insert empty lane, ↑/↓ cycle, Enter promote */
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('keydown', (e) => {
      if (!S || !S.ui || S.ui.view !== 'arrange' || e.defaultPrevented) return;
      const a = document.activeElement;
      if (a && (/INPUT|TEXTAREA|SELECT/.test(a.tagName) || a.isContentEditable)) return;
      if (HX.noEngineScreen && HX.noEngineScreen()) return;
      if (HX.modalOpen && HX.modalOpen()) return;
      const mod = !!(e.metaKey || e.ctrlKey);
      if (mod && e.altKey && !e.shiftKey && (e.code === 'KeyU' || String(e.key || '').toLowerCase() === 'u')) {
        e.preventDefault();
        T.toggleAll();
        return;
      }
      if (mod && e.altKey && e.shiftKey && (e.code === 'KeyT' || String(e.key || '').toLowerCase() === 't')) {
        e.preventDefault();
        T.insertEmptyLane();
        return;
      }
      if (!mod && !e.altKey && !e.shiftKey && T.focused) {
        if (e.key === 'ArrowUp') { e.preventDefault(); T.cycleFocused(-1); return; }
        if (e.key === 'ArrowDown') { e.preventDefault(); T.cycleFocused(1); return; }
        if (e.key === 'Enter') {
          const t = HX.track && HX.track(T.focused.trackId);
          if (t && T.shown(t)) { e.preventDefault(); T.promoteFocused(); }
        }
      }
    });
  }
})();
