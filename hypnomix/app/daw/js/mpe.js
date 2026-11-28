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

  function normReadback(st) {
    const z = normZone(st);
    const members = st && st.members != null ? Number(st.members) : null;
    const mb = st && (st.member_bend_range != null ? st.member_bend_range : st.memberBendRange);
    const gb = st && (st.global_bend_range != null ? st.global_bend_range : st.globalBendRange);
    return {
      zone: z,
      on: z !== 'off',
      members: members,
      member_bend_range: mb != null ? Number(mb) : null,
      global_bend_range: gb != null ? Number(gb) : null,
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

  M.readAll = async function () {
    if (!M.available()) { M.state = {}; return; }
    const tracks = (S.session && S.session.tracks ? S.session.tracks : []).filter((t) => !t.isMaster && !t.isReturn && t.kind === 'midi');
    await Promise.all(tracks.map((t) => M.readTrack(t)));
    if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
  };

  M.apply = async function (trackId, req) {
    const zone = req.zone;
    const payload = { track_id: String(trackId), zone: zone };
    if (zone !== 'off') {
      if (req.members != null && req.members !== '') payload.members = Number(req.members);
      if (req.member_bend_range != null && req.member_bend_range !== '') payload.member_bend_range = Number(req.member_bend_range);
      if (req.global_bend_range != null && req.global_bend_range !== '') payload.global_bend_range = Number(req.global_bend_range);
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

  M.open = function (t) {
    if (!M.available() || !t) return null;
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
    memIn.oninput = () => { members = Number(memIn.value); chosenPreset = ''; syncFields(); };
    mbIn.oninput = () => { memberBend = Number(mbIn.value); chosenPreset = ''; syncFields(); };
    gbIn.oninput = () => { globalBend = Number(gbIn.value); chosenPreset = ''; syncFields(); };

    const fields = h('div.mpe-fields', null,
      h('label', null, 'Zone', zoneSel),
      h('label', null, 'Members (1-15)', memIn),
      h('label', null, 'Member bend (0-96)', mbIn),
      h('label', null, 'Global bend (0-96)', gbIn));

    function close() {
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

    async function submit(clearFilter) {
      refusalBox.hidden = true;
      clearBtn.hidden = true;
      const res = await M.apply(t.id, currentReq(clearFilter));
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
    applyBtn.focus();
    return ov;
  };

  if (HX.on) {
    HX.on('session', () => { M.readAll(); });
    HX.on('live', () => { M.readAll(); });
  }
})();
