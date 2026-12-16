/* HypnoMix · live warp in the clip detail: whether an audio region is warped, Follow tempo, and its warp mode.
   The engine stretches a live-warped region while it plays (from the original files, through a cache filled ahead
   of the playhead), so a change is heard at once: nothing is rendered. Follow tempo (region_set_follow_tempo) makes a
   region keep its beats on the bars when the tempo map changes; switching on keeps what plays now, so unmoved audio
   still plays its original samples. The mode is Live's six names, each played by one engine mode
   (region_set_warp_mode): Beats = crisp, Tones = mixed, Texture / Complex / Complex Pro = smooth, Re-Pitch = repitch
   (varispeed: the pitch follows the speed). It only changes how stretched spans sound. Each is one engine undo step;
   picking another name with the same engine mode (Texture -> Complex) changes only the label, with no engine step.
   A region whose warp is rendered into files (an older warp) is switched with the Assistant; the button says so,
   because the engine would make that two undo steps. Shown when the engine lists region_set_follow_tempo (and with
   the mock session, where it is a local change). Hooks: devices.js (the rows), regions.js (the op path, the region
   fields), live.js (outside changes). */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;
  const H = (HX.opHandlers = HX.opHandlers || {});
  const W = (HX.warpctl = {});
  W.MODES = [['smooth', 'Smooth', 'vocals, pads, mixes'], ['mixed', 'Mixed', 'guitars, keys, bass'], ['crisp', 'Crisp', 'drums'],
    ['repitch', 'Re-Pitch', 'varispeed: the pitch follows the speed']];
  W.MODES_060 = [
    ['beats', 'Beats', 'drums & percussive transients'],
    ['tones', 'Tones', 'vocals, bass & monophonic'],
    ['texture', 'Texture', 'pads & ambient textures'],
    ['repitch', 'Re-Pitch', 'varispeed: pitch follows speed'],
    ['complex', 'Complex', 'polyphonic mixes'],
    ['complex_pro', 'Complex Pro', 'polyphonic mixes with formants'],
  ];
  /* Live's warp modes (the names the select shows) and the engine mode that plays each */
  W.LIVE = [['Beats', 'crisp', 'drums'], ['Tones', 'mixed', 'guitars, keys, bass'], ['Texture', 'smooth', 'pads, textures'],
    ['Re-Pitch', 'repitch', 'varispeed: the pitch follows the speed, like tape'], ['Complex', 'smooth', 'mixes'],
    ['Complex Pro', 'smooth', 'vocals, full mixes']];
  W.LIVE_060_MAP = {
    Beats: 'beats',
    Tones: 'tones',
    Texture: 'texture',
    'Re-Pitch': 'repitch',
    Complex: 'complex',
    'Complex Pro': 'complex_pro',
  };
  const LIVE_DEFAULT = {
    crisp: 'Beats',
    mixed: 'Tones',
    repitch: 'Re-Pitch',
    smooth: 'Complex Pro',
    beats: 'Beats',
    tones: 'Tones',
    texture: 'Texture',
    complex: 'Complex',
    complex_pro: 'Complex Pro',
  };

  /* Engine 0.6.0 supports all 6 distinct warp algorithms + formants + beats transient controls */
  W.isEngine060 = function () {
    const mcp = HX.mcp;
    if (!mcp || !mcp.connected) return false;
    const tools = Array.isArray(mcp.tools) ? mcp.tools : [];
    const has = (name) => (typeof mcp.has === 'function' ? !!mcp.has(name) : tools.includes(name));
    if (has('region_set_pitch') || has('region_detect_transients') || has('mod_add') || has('rack_add_chain')) return true;
    const ver = (mcp.serverInfo && mcp.serverInfo.version) || '';
    return /^(?:0\.[6-9]|[1-9]\d*\.)/.test(String(ver));
  };

  W.engineMode = (name) => {
    if (W.isEngine060()) {
      if (W.LIVE_060_MAP[name]) return W.LIVE_060_MAP[name];
      if (W.MODES_060.some((x) => x[0] === name)) return name;
      if (W.MODES.some((x) => x[0] === name)) return name;
      return null;
    }
    const m = W.LIVE.find((x) => x[0] === name);
    if (m) return m[1];
    if (W.MODES.some((x) => x[0] === name)) return name;
    if (W.MODES_060.some((x) => x[0] === name)) return name;
    return null;
  };
  /* the Live name a clip shows: the one picked here while it still matches the engine's mode, else the usual one */
  W.liveName = (c) => {
    const eng = (c && c.warpMode) || (W.isEngine060() ? 'complex_pro' : 'smooth');
    return c && c.abletonWarpMode && W.engineMode(c.abletonWarpMode) === eng ? c.abletonWarpMode : LIVE_DEFAULT[eng] || 'Complex Pro';
  };
  /* whether the engine lists a tool: its list is missing for a moment while it connects, which is "not yet", never an error */
  const engineHas = (name) => {
    const mcp = HX.mcp;
    if (!mcp) return false;
    return Array.isArray(mcp.tools) ? mcp.tools.includes(name) : (typeof mcp.has === 'function' && !!mcp.has(name));
  };
  const goodBpm = (v) => typeof v === 'number' && Number.isFinite(v) && v > 0;
  const sessionTempo = () => { const v = HX.S && HX.S.session && Number(HX.S.session.tempo); return goodBpm(v) ? v : 120; };
  W.available = () => (HX.mcp && HX.mcp.connected ? engineHas('region_set_follow_tempo') : true);
  const clipOf = (id) => { const f = HX.findClip(id); return f && f.clip; };

  /* what the engine says about a region's warp (region_get_warp) onto the clip */
  W.read = async function (c) {
    if (!c || !HX.mcp || !HX.mcp.connected || !c.real || !engineHas('region_get_warp')) return c;
    const r = await HX.mcp.call('region_get_warp', { region_id: c.id }, { quiet: true });
    if (!r || typeof r !== 'object') return c;                     /* no answer: the clip keeps what it showed */
    c.warped = !!r.warped; c.warpEngine = r.engine || null; c.followTempo = !!r.followTempo;
    c.warpMode = r.mode || null; c.clipBpm = goodBpm(r.clipBpm) ? r.clipBpm : null; c.outOfRange = !!r.outOfRange;
    if (typeof r.formants === 'number' && Number.isFinite(r.formants)) c.warpFormants = r.formants;
    if (typeof r.preserve === 'string' && r.preserve) c.warpPreserve = r.preserve;
    if (typeof r.transientLoop === 'string' && r.transientLoop) c.warpTransientLoop = r.transientLoop;
    if (typeof r.transientEnvelope === 'number' && Number.isFinite(r.transientEnvelope)) c.warpTransientEnvelope = r.transientEnvelope;
    if (typeof r.semitones === 'number' && Number.isFinite(r.semitones)) c.transpose = r.semitones;
    if (typeof r.cents === 'number' && Number.isFinite(r.cents)) c.detune = r.cents;
    c.warpRead = true;
    return c;
  };

  W.state = function (c) {
    if (c.warpEngine === 'render') return 'rendered into files';
    if (c.followTempo) return 'follows the tempo' + (c.clipBpm ? ' · clip ' + Math.round(c.clipBpm * 100) / 100 + ' BPM' : '');
    if (c.warped || c.warpEngine === 'live') return 'heard as it plays';
    return 'not warped';
  };

  let els = null;
  /* the rows of the clip detail for an audio clip (label, value pairs for div.props) */
  W.rows = function (t, c) {
    els = null;
    if (!c || c.kind !== 'audio' || !W.available()) return [];
    const state = h('span.warp-state', { text: W.state(c) });
    const follow = h('button.btn.ghost.warp-follow', { type: 'button', 'aria-label': 'Follow tempo' });
    follow.addEventListener('click', () => W.toggleFollow(t, c));
    const mode = h('select.warp-mode#clipWarpMode', { 'aria-label': 'Warp mode' },
      W.LIVE.map((m) => h('option', { value: m[0], text: m[0] + ' · ' + m[2] })));
    mode.addEventListener('change', () => W.setMode(t, c, mode.value));
    els = { c, state, follow, mode };
    W.sync(c);
    if (c.real && HX.mcp.connected && !c.warpRead && (c.warped || c.followTempo || c.warpEngine)) W.read(c).then(() => W.sync(c)).catch(() => {});
    return [h('span', null, 'Warp'), h('span', null, state), h('span', null, 'Follow tempo'), h('span', null, follow), h('span', null, 'Mode'), h('span', null, mode)];
  };
  /* the rows show the clip as it is now */
  W.sync = function (c) {
    if (HX.warp && HX.warp.syncInspector) HX.warp.syncInspector(c);   /* js/warp_ui.js: Complex Pro's box follows the name */
    if (!els || els.c !== c) return;
    const on = !!c.followTempo, rendered = c.warpEngine === 'render', live = on || c.warped || c.warpEngine === 'live';
    els.state.textContent = W.state(c) + (c.outOfRange ? ' · past the stretch range' : '');
    els.follow.textContent = on ? 'On' : 'Off';
    els.follow.setAttribute('aria-pressed', on ? 'true' : 'false');
    els.follow.classList.toggle('on', on);
    els.follow.disabled = rendered;
    els.follow.dataset.info = rendered
      ? 'This region plays a warp rendered into files: ask the Assistant to switch it to live warp first'
      : on ? 'Follow tempo · on: the region keeps its beats on the bars when the tempo changes · click (or Space) to stop, one undo step'
        : 'Follow tempo · off: the region keeps its time when the tempo changes · click (or Space) to follow the tempo map, heard at once, one undo step';
    els.mode.value = W.liveName(c);
    els.mode.disabled = !live || rendered;
    els.mode.dataset.info = els.mode.disabled
      ? 'Warp mode · for a region with live warp (warp markers, or Follow tempo)'
      : 'Warp mode · how stretched spans sound (Beats: drums · Tones: guitars, keys, bass · Texture, Complex, Complex Pro: pads, vocals, mixes · Re-Pitch: varispeed, the pitch follows the speed); spans at normal speed are unchanged · one undo step';
  };

  W.toggleFollow = function (t, c) {
    if (c.warpEngine === 'render') return;
    const on = !c.followTempo;
    return HX.commit((on ? 'Follow tempo: ' : 'Stop following tempo: ') + c.name, [{ trackId: t.id, param: 'regionFollow', key: c.id, before: !on, after: on }]);
  };
  /* @p mode: a Live name (Beats ... Complex Pro) or an engine mode (beats, tones, texture, complex, complex_pro, smooth, mixed, crisp, repitch) */
  W.setMode = function (t, c, mode) {
    const eng = W.engineMode(mode);
    if (!eng) return;
    const live = W.LIVE.some((x) => x[0] === mode) ? mode : LIVE_DEFAULT[eng];
    const was = c.warpMode || (W.isEngine060() ? 'complex_pro' : 'smooth'), wasLive = W.liveName(c);
    if (was === eng) {                       /* the same engine mode: only the name changes (nothing to undo in the engine) */
      if (wasLive !== live) { c.abletonWarpMode = live; W.sync(c); }
      return;
    }
    return HX.commit('Warp mode ' + (live === mode ? live : eng) + ': ' + c.name,
      [{ trackId: t.id, param: 'regionWarpMode', key: c.id, before: was, after: eng, liveBefore: wasLive, liveAfter: live }]);
  };

  /* Editable Seg. BPM (20..999 BPM) wired directly to region_set_follow_tempo { on: true, clip_bpm } */
  W.setSegBpm = function (t, c, bpm) {
    if (!c || c.warpEngine === 'render') return;
    const n = Number(bpm);
    if (!Number.isFinite(n)) return;
    const next = Math.round(Math.max(20, Math.min(999, n)) * 100) / 100;
    const prev = goodBpm(c.clipBpm) ? c.clipBpm : sessionTempo();
    if (Math.abs(prev - next) < 1e-4 && c.followTempo) return;
    return HX.commit('Clip Seg. BPM ' + next + ': ' + (c.name || c.id), [
      { trackId: (t && t.id) || '', param: 'regionSegBpm', key: c.id, before: prev, after: next },
    ]);
  };

  const readBack = async (op) => { const c = clipOf(op.key); if (c && c.real) { c.warpRead = false; await W.read(c).catch(() => {}); W.sync(c); } };
  H.regionFollow = {
    undo: (op, v) => (v ? 'follow tempo' : 'stop following tempo'),
    get: (op) => { const c = clipOf(op.key); return !!(c && c.followTempo); },
    apply(op, v) {
      const c = clipOf(op.key); if (!c) return;
      c.followTempo = !!v;
      if (v) { c.warped = true; c.warpEngine = 'live'; } else if (!c.real) { c.warped = false; c.warpEngine = null; }
      W.sync(c);
    },
    call: (op, v) => ({ tool: 'region_set_follow_tempo', args: { region_id: op.key, on: !!v } }),
    done: readBack,
  };
  H.regionSegBpm = {
    undo: 'follow tempo',
    get: (op) => {
      const c = clipOf(op.key);
      return (c && goodBpm(c.clipBpm)) ? c.clipBpm : sessionTempo();
    },
    apply(op, v) {
      const c = clipOf(op.key); if (!c) return;
      c.clipBpm = Math.max(20, Math.min(999, Number(v) || 120));
      c.followTempo = true;
      c.warped = true;
      c.warpEngine = 'live';
      W.sync(c);
    },
    call: (op, v) => {
      const c = clipOf(op.key);
      const args = { region_id: op.key, on: true, clip_bpm: Math.max(20, Math.min(999, Number(v) || 120)) };
      const m = c && W.engineMode(W.liveName(c));
      if (m) args.mode = m;
      return { tool: 'region_set_follow_tempo', args };
    },
    done: readBack,
  };
  H.regionWarpMode = {
    undo: 'warp mode',
    get: (op) => { const c = clipOf(op.key); return (c && c.warpMode) || (W.isEngine060() ? 'complex_pro' : 'smooth'); },
    apply(op, v) {
      const c = clipOf(op.key); if (!c) return;
      c.warpMode = v;
      const name = v === op.after ? op.liveAfter : v === op.before ? op.liveBefore : null;
      if (name) c.abletonWarpMode = name;
      W.sync(c);
    },
    call: (op, v) => ({ tool: 'region_set_warp_mode', args: { region_id: op.key, mode: v } }),
    done: readBack,
  };
})();
