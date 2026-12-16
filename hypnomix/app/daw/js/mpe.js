/* HypnoMix · MPE control on MIDI track headers (track_get_mpe / track_set_mpe).

   Only MIDI tracks get the control, and only when the connected engine advertises track_get_mpe and track_set_mpe.
   Audio tracks, buses and older engines show nothing and raise no error.
   Applying sends track_set_mpe (through POST /api/daw/mpe in the app, or directly over MCP) and always reads
   track_get_mpe back: what the track shows is always what the engine reports, never what was asked for.
   If the engine refuses because of a channel filter, its sentence is shown and clear_channel_filter is only sent
   after the person clicks "Clear the channel filter and switch MPE on". */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;

  const DEFAULT_PRESETS = [
    { name: 'lower-15', zone: 'lower', members: 15, member_bend_range: 48, global_bend_range: 2,
      about: 'the standard lower zone: global channel 1, 15 member channels, member bend 48, global bend 2' },
    { name: 'lower-15-bend24', zone: 'lower', members: 15, member_bend_range: 24, global_bend_range: 2,
      about: 'the lower zone for an instrument whose bend range stops at 24 semitones' },
    { name: 'lower-15-bend12', zone: 'lower', members: 15, member_bend_range: 12, global_bend_range: 2,
      about: 'the lower zone for an instrument whose bend range stops at 12 semitones' },
    { name: 'upper-15', zone: 'upper', members: 15, member_bend_range: 48, global_bend_range: 2,
      about: 'the upper zone: global channel 16, 15 member channels from 15 down, member bend 48' },
  ];

  const M = (HX.mpe = {
    state: {},                   // trackId -> last track_get_mpe reply from the engine
    presets: DEFAULT_PRESETS.slice(),
    _presetsLoaded: false,
  });

  M.available = function () {
    const tools = HX.mcp && HX.mcp.tools;
    return !!(HX.mcp && HX.mcp.connected && Array.isArray(tools) &&
      tools.includes('track_get_mpe') && tools.includes('track_set_mpe'));
  };

  M.isChannelFilterError = function (msg) {
    const low = String(msg || '').toLowerCase();
    return low.includes('clear_channel_filter') || (low.includes('channel') && (low.includes('filter') || low.includes('force')));
  };

  function normZone(st) {
    if (!st) return 'off';
    const z = String(st.zone || '').toLowerCase();
    if (z === 'lower' || z === 'upper') return z;
    return 'off';
  }

  // A number from an engine reply or a dialog field, or null when it is
  // missing, empty or not a real number.
  function numOrNull(v) {
    if (v == null || v === '' || typeof v === 'boolean') return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }

  // Whole number held inside lo..hi, or null when there is no usable value.
  function wholeIn(v, lo, hi) {
    const n = numOrNull(v);
    return n == null ? null : Math.max(lo, Math.min(hi, Math.round(n)));
  }

  function normReadback(st) {
    const z = normZone(st);
    const mb = st && (st.member_bend_range != null ? st.member_bend_range : st.memberBendRange);
    const gb = st && (st.global_bend_range != null ? st.global_bend_range : st.globalBendRange);
    return {
      zone: z,
      on: z !== 'off',
      members: st ? numOrNull(st.members) : null,
      member_bend_range: numOrNull(mb),
      global_bend_range: numOrNull(gb),
    };
  }

  M.zoneOf = function (trackId) {
    return normZone(M.state[trackId]);
  };

  M.loadPresets = async function () {
    if (M._presetsLoaded || !(HX.api && HX.api.inApp && HX.api.get)) return M.presets;
    try {
      const r = await HX.api.get('/api/daw/mpe');
      if (r && Array.isArray(r.presets) && r.presets.length) {
        M.presets = r.presets;
        M._presetsLoaded = true;
      }
    } catch (e) {}
    return M.presets;
  };

  M.readTrack = async function (t) {
    if (!M.available() || !t || t.isMaster || t.isReturn || t.kind !== 'midi') return null;
    try {
      const call = HX.liveEngine && HX.liveEngine.quiet ? HX.liveEngine.quiet : (n, a) => HX.mcp.call(n, a, { quiet: true });
      const r = await call('track_get_mpe', { track_id: String(t.id) });
      M.state[t.id] = normReadback(r);
      return M.state[t.id];
    } catch (e) {
      return null;
    }
  };

  // One sweep at a time. 'session' and 'live' events can arrive in bursts;
  // a request that lands during a sweep runs once more after it, instead of
  // starting a parallel read of every MIDI track.
  let readAllJob = null;
  let readAllAgain = false;
  M.readAll = function () {
    if (readAllJob) { readAllAgain = true; return readAllJob; }
    readAllJob = (async () => {
      try {
        do {
          readAllAgain = false;
          await readAllNow();
        } while (readAllAgain);
      } finally {
        readAllJob = null;
        readAllAgain = false;
      }
    })();
    return readAllJob;
  };

  async function readAllNow() {
    if (!M.available()) { M.state = {}; return; }
    const tracks = (S.session && S.session.tracks ? S.session.tracks : []).filter((t) => !t.isMaster && !t.isReturn && t.kind === 'midi');
    await Promise.all(tracks.map((t) => M.readTrack(t)));
    // Forget tracks that are no longer in the session.
    const live = new Set(tracks.map((t) => String(t.id)));
    Object.keys(M.state).forEach((id) => { if (!live.has(String(id))) delete M.state[id]; });
    if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
  }

  M.apply = async function (trackId, req) {
    req = req || {};
    const zone = req.zone;
    const payload = { track_id: String(trackId), zone: zone };
    if (zone !== 'off') {
      // MPE allows 1-15 member channels and bend ranges of 0-96 semitones;
      // an empty or non-numeric field is left out so the engine keeps its own.
      const members = wholeIn(req.members, 1, 15);
      const memberBend = wholeIn(req.member_bend_range, 0, 96);
      const globalBend = wholeIn(req.global_bend_range, 0, 96);
      if (members != null) payload.members = members;
      if (memberBend != null) payload.member_bend_range = memberBend;
      if (globalBend != null) payload.global_bend_range = globalBend;
      if (req.clear_channel_filter === true) payload.clear_channel_filter = true;
    }
    try {
      let readback;
      if (HX.api && HX.api.inApp && HX.api.post) {
        const res = await HX.api.post('/api/daw/mpe', payload);
        readback = res && res.mpe;
      } else {
        await HX.mcp.call('track_set_mpe', payload);
        readback = await HX.mcp.call('track_get_mpe', { track_id: String(trackId) }, { quiet: true });
      }
      M.state[trackId] = normReadback(readback);
      if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
      return { ok: true, mpe: M.state[trackId] };
    } catch (e) {
      const msg = (e && e.body && e.body.error) || (e && e.message) || 'could not set MPE';
      const cf = Boolean((e && e.body && e.body.channel_filter) || M.isChannelFilterError(msg));
      return { ok: false, channelFilter: cf, error: msg };
    }
  };

  M.toggle = function (t) {
    if (!M.available() || !t || t.isMaster || t.isReturn || t.kind !== 'midi') return null;
    const st = M.state[t.id];
    const z = normZone(st);
    const on = z !== 'off';
    const detail = on && st
      ? 'MPE: ' + z + ' (' + (st.members != null ? st.members + ' members' : '') +
        (st.member_bend_range != null ? ', bend ' + st.member_bend_range + ' / ' + (st.global_bend_range != null ? st.global_bend_range : 2) : '') + ') · click to change'
      : 'MPE: off · click to set';
    const b = h('button.tog.mpe', {
      'data-info': detail,
      'aria-label': 'MPE for ' + t.name + ': ' + z,
      'aria-pressed': String(on),
      onpointerdown: (e) => e.stopPropagation(),
      onclick: (e) => { e.stopPropagation(); M.open(t); },
    }, 'MPE ' + z);
    b.classList.toggle('on', on);
    return b;
  };

  let closeOpenDialog = null;

  M.open = function (t) {
    if (!M.available() || !t) return null;
    // Only one MPE dialog at a time.
    if (closeOpenDialog) closeOpenDialog();
    M.loadPresets();
    const cur = M.state[t.id] || { zone: 'off', members: 15, member_bend_range: 48, global_bend_range: 2 };
    let zone = cur.zone || 'off';
    let members = cur.members != null ? cur.members : 15;
    let memberBend = cur.member_bend_range != null ? cur.member_bend_range : 48;
    let globalBend = cur.global_bend_range != null ? cur.global_bend_range : 2;
    let chosenPreset = zone === 'off' ? 'off' : '';

    const prevFocus = document.activeElement;
    const ov = h('div.overlay.hx-confirm.mpe-dlg', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'MPE for ' + t.name });
    const presetsBox = h('div.mpe-presets');
    const zoneSel = h('select', { 'aria-label': 'Zone' },
      h('option', { value: 'off' }, 'off'),
      h('option', { value: 'lower' }, 'lower'),
      h('option', { value: 'upper' }, 'upper'));
    const memIn = h('input', { type: 'number', min: '1', max: '15', step: '1', 'aria-label': 'Member channels' });
    const mbIn = h('input', { type: 'number', min: '0', max: '96', step: '1', 'aria-label': 'Member bend range' });
    const gbIn = h('input', { type: 'number', min: '0', max: '96', step: '1', 'aria-label': 'Global bend range' });
    const refusalBox = h('div.mpe-refusal', { hidden: true });
    const errText = h('p');
    const clearBtn = h('button.btn.primary', { type: 'button', hidden: true }, 'Clear the channel filter and switch MPE on');
    refusalBox.append(errText, clearBtn);

    const presetBtns = [];
    function syncFields() {
      zoneSel.value = zone;
      memIn.value = String(members);
      mbIn.value = String(memberBend);
      gbIn.value = String(globalBend);
      const isOff = zone === 'off';
      memIn.disabled = isOff;
      mbIn.disabled = isOff;
      gbIn.disabled = isOff;
      presetBtns.forEach((b) => b.classList.toggle('sel', b.dataset.preset === chosenPreset));
    }

    const offBtn = h('button.mpe-preset', {
      type: 'button', 'data-preset': 'off',
      onclick: () => { zone = 'off'; chosenPreset = 'off'; syncFields(); },
    }, h('b', null, 'Off'), h('small', null, 'Switch MPE off on this track'));
    presetsBox.append(offBtn);
    presetBtns.push(offBtn);

    M.presets.forEach((p) => {
      const btn = h('button.mpe-preset', {
        type: 'button', 'data-preset': p.name,
        onclick: () => {
          zone = p.zone;
          members = p.members;
          memberBend = p.member_bend_range;
          globalBend = p.global_bend_range;
          chosenPreset = p.name;
          syncFields();
        },
      }, h('b', null, p.name), h('small', null, p.about));
      presetsBox.append(btn);
      presetBtns.push(btn);
    });

    zoneSel.onchange = () => { zone = zoneSel.value; chosenPreset = zone === 'off' ? 'off' : ''; syncFields(); };
    // While typing, keep what the user typed (an empty field stays empty);
    // the value is tidied into range when the field is left.
    const markCustom = () => {
      chosenPreset = '';
      presetBtns.forEach((b) => b.classList.toggle('sel', b.dataset.preset === chosenPreset));
    };
    memIn.oninput = () => { members = memIn.value === '' ? '' : Number(memIn.value); markCustom(); };
    mbIn.oninput = () => { memberBend = mbIn.value === '' ? '' : Number(mbIn.value); markCustom(); };
    gbIn.oninput = () => { globalBend = gbIn.value === '' ? '' : Number(gbIn.value); markCustom(); };
    memIn.onchange = () => { const v = wholeIn(members, 1, 15); members = v == null ? 15 : v; syncFields(); };
    mbIn.onchange = () => { const v = wholeIn(memberBend, 0, 96); memberBend = v == null ? 48 : v; syncFields(); };
    gbIn.onchange = () => { const v = wholeIn(globalBend, 0, 96); globalBend = v == null ? 2 : v; syncFields(); };

    const fields = h('div.mpe-fields', null,
      h('label', null, 'Zone', zoneSel),
      h('label', null, 'Members (1-15)', memIn),
      h('label', null, 'Member bend (0-96)', mbIn),
      h('label', null, 'Global bend (0-96)', gbIn));

    function close() {
      if (closeOpenDialog === close) closeOpenDialog = null;
      document.removeEventListener('keydown', onKey, true);
      ov.remove();
      if (prevFocus && prevFocus.focus) try { prevFocus.focus(); } catch (e) {}
    }
    function onKey(e) {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    }

    function currentReq(clearFilter) {
      return {
        zone: zone,
        members: members,
        member_bend_range: memberBend,
        global_bend_range: globalBend,
        clear_channel_filter: clearFilter === true,
      };
    }

    let submitting = false;
    async function submit(clearFilter) {
      if (submitting) return;
      submitting = true;
      refusalBox.hidden = true;
      clearBtn.hidden = true;
      let res;
      try {
        res = await M.apply(t.id, currentReq(clearFilter));
      } catch (e) {
        res = { ok: false, channelFilter: false, error: (e && e.message) || 'could not set MPE' };
      } finally {
        submitting = false;
      }
      if (res.ok) {
        close();
        return;
      }
      errText.textContent = res.error;
      refusalBox.hidden = false;
      clearBtn.hidden = !res.channelFilter;
    }

    clearBtn.onclick = () => submit(true);
    const applyBtn = h('button.btn.primary', { type: 'button', onclick: () => submit(false) }, 'Apply');
    const cancelBtn = h('button.btn.ghost', { type: 'button', onclick: close }, 'Cancel');

    ov.append(h('div.confirm', null,
      h('h3', null, 'MPE · ' + t.name),
      h('div.confirm-body', null, presetsBox, fields, refusalBox),
      h('div.row', null, cancelBtn, applyBtn)));
    ov.addEventListener('pointerdown', (e) => { if (e.target === ov) close(); });
    syncFields();
    document.body.append(ov);
    document.addEventListener('keydown', onKey, true);
    closeOpenDialog = close;
    applyBtn.focus();
    return ov;
  };

  if (HX.on) {
    HX.on('session', () => { M.readAll(); });
    HX.on('live', () => { M.readAll(); });
  }
})();
