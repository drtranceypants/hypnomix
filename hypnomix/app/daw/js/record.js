/* HypnoDAW · Record mode: one input per track, big clock, meter bridge, soundcheck,
   virtual soundcheck, and a scan offer on stop after recording. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, T = HX.T, h = HX.h;

  const R = (HX.record = {
    clockMode: 'bbt',      // 'bbt' | 'time'
    clockSize: 'm',        // 's' | 'm' | 'l'
    inputsOpen: false,
    inputs: [],
    selectedInputs: {},
    clipLatch: {},         // trackId → boolean (stays latched until clicked)
    advice: {},            // trackId → string
    checking: {},          // trackId → boolean
    vscOn: false,
    vscSaved: {},          // trackId → previous monitor mode
    wasRecording: false,
    recStartMs: 0,
    recElapsedSec: 0,
    diskFreeBytes: null,
    scanOffer: false,
  });

  let root = null, bridgeRefs = {}, clockEl = null, recTimerEl = null, diskTimeEl = null;
  const ctxs = new WeakMap();

  function micSvg() {
    if (typeof document === 'undefined' || !document.createElementNS) {
      return h('svg', { viewBox: '0 0 24 24', width: '32', height: '32', fill: 'none', stroke: 'currentColor', 'aria-hidden': 'true' });
    }
    const ns = 'http://www.w3.org/2000/svg';
    const s = document.createElementNS(ns, 'svg');
    s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('width', '32');
    s.setAttribute('height', '32');
    s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', '1.6');
    s.setAttribute('stroke-linecap', 'round');
    s.setAttribute('stroke-linejoin', 'round');
    s.setAttribute('aria-hidden', 'true');
    ['M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z', 'M5 11a7 7 0 0 0 14 0', 'M12 18v3', 'M8 21h8'].forEach((d) => {
      const p = document.createElementNS(ns, 'path');
      p.setAttribute('d', d);
      s.appendChild(p);
    });
    return s;
  }

  async function callTool(name, args) {
    if (HX.mcp && HX.mcp.connected) {   /* a real session: the engine or nothing, never the demo's made-up inputs or tracks */
      if (HX.mcp.has && !HX.mcp.has(name)) throw new Error('This engine has no ' + name + ' yet');
      return HX.mcp.call(name, args || {});
    }
    if (HX.mockTools && typeof HX.mockTools[name] === 'function') {
      HX.log && HX.log('mock', name + ' ' + JSON.stringify(args || {}));
      return HX.mockTools[name](args || {});
    }
    throw new Error('Tool not available: ' + name);
  }
  R.callTool = callTool;
  /* like the other engine-dependent features: on a real engine the I/O controls show only when its tools/list has them */
  /* the Record tab's note: the format takes are really written in. Settings -> Record's File Type, Bit Depth and Create Fades
     reach an engine that has session_set_record_format (0.5.0); an older engine records in the session's own format */
  R.recordFormatText = () => {
    const get = (k) => (HX.settings && typeof HX.settings.get === 'function' ? HX.settings.get('record_warp_launch', k) : undefined);
    const applied = !!(HX.mcp && HX.mcp.connected && (HX.mcp.has ? HX.mcp.has('session_set_record_format')
      : (Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('session_set_record_format'))));
    if (!applied) {
      return 'Takes are recorded in the session\u2019s own file format (32-bit float WAV in a new session) with short edge fades. ' +
        'File Type, Bit Depth and Create Fades in Settings need HypnoDAW engine 0.5.0.';
    }
    const ft = ['wav', 'aiff', 'flac'].includes(get('file_type')) ? get('file_type') : 'wav';
    let bd = [16, 24, 32].includes(Number(get('bit_depth'))) ? Number(get('bit_depth')) : 24;
    const flacFloat = ft === 'flac' && bd === 32;
    if (flacFloat) bd = 24;
    const fades = get('create_fades') !== false;
    return 'Takes are recorded as ' + (bd === 32 ? '32-bit float' : bd + '-bit') + ' ' + ft.toUpperCase() +
      (flacFloat ? ' (FLAC has no 32-bit float)' : '') +
      (fades ? ', with short fades at the clip edges' : ', with no fades at the clip edges') +
      '. Change it in Settings \u2192 Record.';
  };
  R.ioReady = (...names) => !(HX.mcp && HX.mcp.connected) || names.every((n) => HX.mcp.has ? HX.mcp.has(n) : true);
  const NO_IO = 'This engine has no input routing tools yet: arm tracks and set inputs in the Mixer, or update the engine';
  /* a refused click says why (and redraws, so a select shows what the track really has) instead of failing silently */
  const said = (p) => Promise.resolve(p).catch((e) => { HX.toast && HX.toast(e.message, 4000); render(); });

  /* Same thresholds as hypnomix/studio/soundcheck.py (24-bit recording: peaks around -12 to -6 dBFS). */
  R.NO_SIGNAL_DB = -90;
  R.soundcheckAdvice = function (stats) {
    const peak = Number(stats.peak);
    const clips = Number(stats.clips || 0);
    const floor = stats.floor == null ? -90 : Number(stats.floor);
    const loud = stats.loud == null ? peak - 6 : Number(stats.loud);
    const lines = [];
    /* silence (a meter floor of -120, or nothing at all) is no level to correct: say so instead of "turn up 110 dB" */
    if (!isFinite(peak) || peak <= R.NO_SIGNAL_DB) {
      return 'No signal: nothing reached this input. Check the cable, that the right input is chosen for this track, ' +
        'and that the preamp gain (and phantom power for a condenser mic) is on, then play and check again.';
    }
    if (clips > 0 || peak > -1) {
      const down = Math.max(6, Math.round(peak + 12));
      lines.push('TOO HOT: peaks at ' + peak.toFixed(1) + ' dBFS' + (clips ? ' (' + clips + ' clipped)' : '') +
        '. Turn the preamp gain down about ' + down + ' dB.');
    } else if (peak > -4) {
      lines.push('Hot: peaks at ' + peak.toFixed(1) + ' dBFS. Turn the gain down about 4 dB.');
    } else if (peak < -24) {
      const up = Math.round(Math.abs(peak + 10));
      lines.push('Too quiet: peaks at ' + peak.toFixed(1) + ' dBFS. Turn the gain up about ' + up + ' dB.');
    } else if (peak < -16) {
      const up = Math.round(Math.abs(peak + 10));
      lines.push('A bit low: peaks at ' + peak.toFixed(1) + ' dBFS. Turn the gain up about ' + up + ' dB for ideal level.');
    } else {
      lines.push('Good level: peaks at ' + peak.toFixed(1) + ' dBFS, ' + Math.round(Math.abs(peak)) + ' dB of headroom.');
    }
    const snr = loud - floor;
    if (floor > -50) {
      lines.push('Noisy: ' + Math.round(floor) + ' dBFS between notes. Check mic distance or room noise.');
    } else if (snr < 30 && peak > -60) {
      lines.push('Signal is only ' + Math.round(snr) + ' dB above the noise. Get closer to the mic or play louder.');
    }
    return lines.join(' ');
  };

  R.freeDiskSeconds = function (freeBytes, armedCount, sampleRate) {
    const free = Number(freeBytes);
    if (freeBytes == null || !Number.isFinite(free) || free < 0) return null;
    const ch = Math.max(1, armedCount || 1);
    const srIn = Number(sampleRate || (S.session && S.session.sampleRate));
    const sr = Number.isFinite(srIn) && srIn > 0 ? srIn : 48000;
    const bytesPerSec = ch * sr * 4; // takes are 32-bit float WAV (4 bytes per sample) until the engine applies Bit Depth
    return Math.floor(free / bytesPerSec);
  };

  R.fmtDuration = function (sec) {
    if (sec == null || !isFinite(sec)) return '—';
    const s = Math.max(0, Math.floor(sec));
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    if (hrs > 0) return hrs + 'h ' + String(mins).padStart(2, '0') + 'm';
    return String(mins).padStart(2, '0') + ':' + String(rem).padStart(2, '0');
  };

  async function refreshDisk() {
    if (!HX.api || !HX.api.inApp) return;
    try {
      const d = await HX.api.get('/api/diskcare/state');
      if (d && typeof d.free === 'number' && Number.isFinite(d.free)) R.diskFreeBytes = d.free;
    } catch (e) {}
  }

  R.openInputs = async function () {
    /* the engine's shape: {ports: [{port, pretty_name, channel}]} (libs/surfaces/mcp_http, io_list_hardware) */
    const res = await callTool('io_list_hardware', { direction: 'input' });
    R.inputs = ((res && res.ports) || []).map((p, i) => ({ id: p.port, name: p.pretty_name || p.port || ('Input ' + (i + 1)) }));
    R.inputsOpen = true;
    R.inputs.forEach((inp) => { if (R.selectedInputs[inp.id] === undefined) R.selectedInputs[inp.id] = false; });
    render();
    return R.inputs;
  };

  R.createFromInputs = async function (inputs) {
    const chosen = inputs || R.inputs.filter((inp) => R.selectedInputs[inp.id]);
    if (!chosen.length) { HX.toast && HX.toast('Select at least one input first'); return { trackIds: [] }; }
    const make = () => callTool('tracks_from_inputs', { ports: chosen.map((inp) => inp.id) });
    const real = !!(HX.mcp && HX.mcp.connected && HX.loadFromEngine);
    const one = real && HX.engineJob && HX.engineJob.around;
    /* a real session: the new tracks are made and armed as one undo step, and read back from the engine */
    const res = one
      ? await HX.engineJob.around('Add ' + chosen.length + ' track' + (chosen.length === 1 ? '' : 's') + ' to record on', async () => {
        const got = await make();
        for (const id of (got && got.trackIds) || []) await callTool('track_set_rec_enable', { id: String(id), value: true });
        return got;
      })
      : await make();
    const ids = (res && res.trackIds) || [];
    if (real && !one) {
      await (HX.reloadKeepingHistory || HX.loadFromEngine)();
      const ops = ids.filter((id) => HX.track(id) && !HX.track(id).arm).map((id) => ({ trackId: id, param: 'arm', before: false, after: true }));
      if (ops.length && HX.commit) await HX.commit('Arm ' + ops.length + ' new track(s)', ops);
    }
    R.inputsOpen = false;
    R.selectedInputs = {};
    render();
    HX.toast && HX.toast('Created ' + (ids.length || chosen.length) + ' track(s)');
    return res;
  };

  R.setMonitoring = async function (trackId, mode) {
    if (!R.ioReady('track_set_monitoring')) {
      throw new Error('This engine has no track_set_monitoring yet');
    }
    const t = HX.track(trackId);
    if (HX.cueMon && typeof HX.cueMon.setTrackMonitor === 'function') {
      const res = await HX.cueMon.setTrackMonitor(t || trackId, mode);
      render();
      return res;
    }
    const res = await callTool('track_set_monitoring', { track_id: trackId, mode });
    if (t) t.monitor = mode;
    render();
    return res;
  };

  /* a track with no meter yet (just created, engine not polled) reads as silence instead of throwing */
  const meterOf = (t) => {
    const m = (t && t.meter) || {};
    const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : -120);
    return { pk: num(m.pk), l: num(m.l), r: num(m.r), clip: !!m.clip };
  };
  R.checkTrackLevel = function (trackId, overrideStats) {
    const t = HX.track(trackId);
    if (!t) return '';
    const m = meterOf(t);
    const stats = overrideStats || {
      peak: Math.max(m.pk, m.l, m.r),
      clips: m.clip ? 1 : 0,
      floor: Math.min(m.l, m.r, -65),
      loud: Math.max(m.l, m.r),
    };
    const msg = R.soundcheckAdvice(stats);
    R.advice[trackId] = msg;
    render();
    return msg;
  };

  R.clearClip = function (trackId) {
    R.clipLatch[trackId] = false;
    const t = HX.track(trackId);
    if (t && t.meter) { t.meter.clip = false; t.meter.pk = -100; }
    render();
  };

  R.clearAllClips = function () {
    Object.keys(R.clipLatch).forEach((id) => { R.clipLatch[id] = false; });
    (S.session ? S.session.tracks : []).forEach((t) => { if (t.meter) { t.meter.clip = false; t.meter.pk = -100; } });
    render();
  };

  R.toggleVirtualSoundcheck = async function () {
    const armed = (S.session ? S.session.tracks : []).filter((t) => t.arm);
    if (!R.vscOn) {
      if (!armed.length) { HX.toast && HX.toast('Arm at least one track for virtual soundcheck'); return false; }
      /* playing from the start with Record on would record over the take: the person turns Record off first */
      if (T.rec) { HX.toast && HX.toast('Turn Record off first: the virtual soundcheck only plays the recording back'); return false; }
      R.vscSaved = {};
      try {
        for (const t of armed) {
          const prev = t.monitor || 'auto';
          await callTool('track_set_monitoring', { track_id: t.id, mode: 'disk' });
          R.vscSaved[t.id] = prev;
          t.monitor = 'disk';
        }
      } catch (e) {   /* half switched: put back the ones that changed */
        for (const id of Object.keys(R.vscSaved)) {
          try { await callTool('track_set_monitoring', { track_id: id, mode: R.vscSaved[id] }); const t = HX.track(id); if (t) t.monitor = R.vscSaved[id]; } catch (e2) {}
        }
        R.vscSaved = {};
        HX.toast && HX.toast('Virtual soundcheck: ' + e.message, 4000);
        render();
        return false;
      }
      R.vscOn = true;
      HX.locate && HX.locate(0);
      HX.play && HX.play(0);
    } else {
      if (T.playing && HX.stop) { try { await HX.stop(); } catch (e) {} }
      /* restore every track it can, then always leave the mode: a failure (engine gone) must not keep the
         button stuck on; the toast names the tracks whose monitoring still needs a look */
      const failed = [];
      for (const id of Object.keys(R.vscSaved)) {
        const prev = R.vscSaved[id];
        const t = HX.track(id);
        try {
          await callTool('track_set_monitoring', { track_id: id, mode: prev });
        } catch (e) {
          failed.push((t && t.name) || id);
        }
        if (t) t.monitor = prev;
      }
      R.vscSaved = {};
      R.vscOn = false;
      if (failed.length && HX.toast) {
        HX.toast('Virtual soundcheck off, but monitoring could not be restored on ' + failed.join(', ') +
          ': check those tracks\u2019 monitoring in the Mixer.', 5000);
      }
    }
    render();
    return R.vscOn;
  };

  /* the Review view's own scan: it asks "Save and scan?" first (the scan saves the session), then follows the job */
  R.startScan = async function () {
    R.scanOffer = false;
    render();
    if (typeof HX.runScan === 'function') { HX.runScan(); return true; }
    HX.setView && HX.setView('review');
    return false;
  };

  function updateClock(beat, now) {
    if (!clockEl) return;
    const txt = R.clockMode === 'bbt' ? HX.bbtStr(beat) : HX.timeStr(HX.beatsToSec(beat));
    if (clockEl.textContent !== txt) clockEl.textContent = txt;
    const recording = !!(T.playing && T.rec);
    if (recording && R.recStartMs) R.recElapsedSec = (now - R.recStartMs) / 1000;
    if (recTimerEl) {
      const rt = recording ? 'REC ' + R.fmtDuration(R.recElapsedSec) : 'Standby';
      if (recTimerEl.textContent !== rt) recTimerEl.textContent = rt;
      recTimerEl.classList.toggle('live', recording);
    }
    if (diskTimeEl) {
      const armedN = S.session ? S.session.tracks.filter((t) => t.arm).length : 0;
      const freeSec = R.freeDiskSeconds(R.diskFreeBytes, armedN, S.session && S.session.sampleRate);
      const dtTxt = freeSec != null ? R.fmtDuration(freeSec) + ' disk free' : 'Disk time: —';
      if (diskTimeEl.textContent !== dtTxt) diskTimeEl.textContent = dtTxt;
    }
  }

  function render() {
    if (!root || !S.session) return;
    root.innerHTML = '';
    bridgeRefs = {};
    const wrap = h('div.rec-view');

    /* Scan offer banner after stopping a recording */
    if (R.scanOffer) {
      wrap.append(h('div.rec-banner', { role: 'status' },
        h('span', null, 'Scan this take?'),
        h('button.btn.primary', { type: 'button', onclick: () => R.startScan() }, 'Scan'),
        h('button.btn', { type: 'button', onclick: () => { R.scanOffer = false; render(); } }, 'Dismiss')));
    }

    /* Top row: Big clock + toolbar */
    const clockBox = h('div.rec-clock-box.sz-' + R.clockSize);
    clockEl = h('div.rec-clock-num', { 'data-info': 'Big clock · toggle bars:beats or min:sec' },
      R.clockMode === 'bbt' ? HX.bbtStr(HX.pos()) : HX.timeStr(HX.beatsToSec(HX.pos())));
    recTimerEl = h('span.rec-timer' + (T.playing && T.rec ? '.live' : ''), { 'data-pin': '1' }, T.playing && T.rec ? 'REC ' + R.fmtDuration(R.recElapsedSec) : 'Standby');
    const armedN = S.session.tracks.filter((t) => t.arm).length;
    const freeSec = R.freeDiskSeconds(R.diskFreeBytes, armedN, S.session.sampleRate);
    diskTimeEl = h('span.rec-disk', { 'data-pin': '1' }, freeSec != null ? R.fmtDuration(freeSec) + ' disk free' : 'Disk time: —');
    const clockControls = h('div.rec-clock-ctrl', null,
      h('button.btn.sm' + (R.clockMode === 'bbt' ? '.on' : ''), { type: 'button', onclick: () => { R.clockMode = 'bbt'; render(); } }, 'Bars:Beats'),
      h('button.btn.sm' + (R.clockMode === 'time' ? '.on' : ''), { type: 'button', onclick: () => { R.clockMode = 'time'; render(); } }, 'Min:Sec'),
      h('span.rec-sep'),
      ['s', 'm', 'l'].map((sz) => h('button.btn.sm' + (R.clockSize === sz ? '.on' : ''), { type: 'button', onclick: () => { R.clockSize = sz; render(); } }, sz.toUpperCase())),
      h('span.rec-sep'),
      recTimerEl,
      diskTimeEl);
    clockBox.append(clockEl, clockControls);

    let llBtn = null;
    if (HX.lowLatency && typeof HX.lowLatency.getSummary === 'function') {
      const sum = HX.lowLatency.getSummary();
      const llOn = !!sum.enabled;
      const bypassed = Number(sum.bypassedCount) || 0;
      const savedMs = Number(sum.savedMs) || 0;
      const llLbl = llOn
        ? (bypassed > 0
            ? 'Low-Latency ON · -' + savedMs.toFixed(1) + ' ms (' + bypassed + ')'
            : 'Low-Latency ON')
        : 'Low-Latency';
      const llTip = llOn
        ? 'Low-Latency Mode ON · ' + (bypassed > 0
            ? 'bypassed ' + bypassed + ' plug-in' + (bypassed === 1 ? '' : 's') + ' (saved ' + savedMs.toFixed(1) + ' ms)'
            : 'all active plug-ins under ' + sum.thresholdMs + ' ms') + ' · right-click for options'
        : 'Low-Latency Monitoring Mode · bypass high-latency plug-ins (≥ ' + sum.thresholdMs + ' ms) while recording · right-click for options';
      llBtn = h('button.btn.rec-ll-btn' + (llOn ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(llOn),
        title: llTip,
        'data-info': llTip,
        onclick: () => said(HX.lowLatency.toggle()),
        oncontextmenu: (e) => {
          if (e && e.preventDefault) e.preventDefault();
          if (HX.lowLatency.openMenu) HX.lowLatency.openMenu(llBtn);
        },
      }, llLbl);
    }

    let cueCtl = null;
    if (HX.cueMon && typeof HX.cueMon.getState === 'function') {
      const cs = HX.cueMon.getState();
      const isCue = cs.soloMode === 'cue';
      const soloCueBtn = h('button.btn.sm.rec-cue-mode' + (isCue ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(isCue),
        'aria-label': 'Toggle Solo vs Headphone Cue mode',
        title: isCue ? 'Headphone Cue / PFL active — click for Solo-in-Place' : 'Solo-in-Place active — click for Headphone Cue (PFL)',
        'data-info': 'Switch between Solo-in-Place (Solo) and Headphone Cue (🎧 Cue)',
        onclick: () => said(HX.cueMon.toggleSoloMode()),
      }, isCue ? '🎧 Cue' : 'Solo');

      const outs = Array.isArray(cs.hardwareOutputs) ? cs.hardwareOutputs : [];
      const cueOutSel = h('select.rec-mon.rec-cue-out', {
        'aria-label': 'Cue headphone output pair',
        'data-info': 'Hardware stereo output pair for Headphone Cue monitoring',
        onchange: () => said(HX.cueMon.setCueOutPair(cueOutSel.value)),
      }, outs.map((p) => h('option', { value: p.id, selected: p.id === cs.cueOutPair }, p.shortLabel || p.label)));

      const cueSettingsBtn = h('button.btn.sm.ghost.rec-cue-settings', {
        type: 'button',
        'aria-label': 'Open Monitoring & Cue Settings',
        'data-info': 'Open Monitoring & Low-Latency Settings',
        onclick: () => { if (HX.settings && typeof HX.settings.open === 'function') HX.settings.open('monitoring'); },
      }, 'Settings…');

      cueCtl = h('div.rec-cue-ctl', {
        role: 'group',
        'aria-label': 'Headphone Cue monitoring',
        style: { display: 'inline-flex', alignItems: 'center', gap: '4px', flexShrink: '0' },
      }, soloCueBtn, cueOutSel, cueSettingsBtn);
    }

    const actions = h('div.rec-actions', null,
      h('button.btn.primary', { type: 'button', disabled: !R.ioReady('io_list_hardware', 'tracks_from_inputs'), 'data-info': R.ioReady('io_list_hardware', 'tracks_from_inputs') ? 'One armed track per chosen hardware input' : NO_IO, onclick: () => said(R.openInputs()) }, 'Set up from inputs'),
      h('button.btn' + (R.vscOn ? '.on' : ''), {
        type: 'button', 'aria-pressed': String(R.vscOn), disabled: !R.vscOn && !R.ioReady('track_set_monitoring'),
        title: 'Play the recording through the inputs\u2019 strips',
        'data-info': 'Virtual soundcheck: play the recording through the inputs\u2019 strips',
        onclick: () => said(R.toggleVirtualSoundcheck()),
      }, 'Playback via Input Strips'),
      llBtn,
      cueCtl,
      h('button.btn', { type: 'button', onclick: () => R.clearAllClips() }, 'Clear clips'));
    const defaultsNote = h('div.rec-defaults', null, R.recordFormatText());
    wrap.append(clockBox, actions, defaultsNote);
    if (HX.bindToolbarOverflow) {
      HX.bindToolbarOverflow(clockControls, { keepFirst: 2, label: 'More' });
      HX.bindToolbarOverflow(actions, { keepFirst: 1, label: 'More' });
    }

    /* Hardware input picker */
    if (R.inputsOpen) {
      const panel = h('div.rec-inputs');
      panel.append(h('h3', null, 'Hardware inputs'));
      const grid = h('div.rec-inputs-grid');
      R.inputs.forEach((inp) => {
        const cb = h('input', { type: 'checkbox', checked: !!R.selectedInputs[inp.id], onchange: () => { R.selectedInputs[inp.id] = cb.checked; } });
        grid.append(h('label.rec-inp-item', null, cb, h('span', null, inp.name)));
      });
      panel.append(grid, h('div.rec-inputs-foot', null,
        h('button.btn.primary', { type: 'button', onclick: () => said(R.createFromInputs()) }, 'Create tracks'),
        h('button.btn', { type: 'button', onclick: () => { R.inputsOpen = false; render(); } }, 'Cancel')));
      wrap.append(panel);
    }

    /* Meter bridge: all armed tracks in one row */
    const armedTracks = S.session.tracks.filter((t) => t.arm);
    const bridge = h('div.rec-bridge');
    bridge.append(h('h3', null, 'Meter bridge (' + armedTracks.length + ' armed)'));
    const row = h('div.rec-bridge-row');
    if (!armedTracks.length) {
      const firstAudio = S.session.tracks.find((t) => !t.kind || t.kind === 'audio') || S.session.tracks[0] || null;
      const canIo = R.ioReady('io_list_hardware', 'tracks_from_inputs');
      row.append(h('div.rec-empty.hx-empty', null,
        h('div.hx-empty-ico', null, micSvg()),
        h('b.hx-empty-title', null, 'No tracks armed'),
        h('p.hx-empty-sub', null, 'Arm a track below or map hardware inputs to populate the meter bridge.'),
        h('div.hx-empty-acts', null,
          h('button.btn.primary', {
            type: 'button',
            disabled: !firstAudio,
            onclick: () => firstAudio && HX.edit({ trackId: firstAudio.id, param: 'arm' }, true, 'Arm ' + firstAudio.name),
          }, 'Arm First Track'),
          h('button.btn', {
            type: 'button',
            disabled: !canIo,
            'data-info': canIo ? 'Open hardware audio input routing' : NO_IO,
            onclick: () => said(R.openInputs()),
          }, 'Hardware Inputs'))));
    } else {
      armedTracks.forEach((t) => {
        const cv = h('canvas.rec-meter');
        const mPk = meterOf(t).pk;
        const pk = h('div.rec-pk', null, mPk < -70 ? '-∞' : mPk.toFixed(1));
        const clipped = !!R.clipLatch[t.id];
        const clipBtn = h('button.rec-clip' + (clipped ? '.on' : ''), {
          type: 'button', 'aria-label': 'Clear clip on ' + t.name,
          onclick: () => R.clearClip(t.id),
        }, 'CLIP');
        row.append(h('div.rec-cell', { style: { '--c': t.color } }, clipBtn, cv, pk, h('div.rec-cell-name', null, t.name)));
        bridgeRefs[t.id] = { cv, pk, clipBtn };
      });
    }
    bridge.append(row);
    wrap.append(bridge);

    /* Per-track list: arm, monitoring, soundcheck */
    const list = h('div.rec-tracks');
    list.append(h('h3', null, 'Tracks'));
    S.session.tracks.forEach((t) => {
      const armBtn = h('button.tog.r' + (t.arm ? '.on' : ''), {
        type: 'button', 'aria-pressed': String(!!t.arm),
        'aria-label': 'Arm ' + t.name + ' for recording', title: (t.arm ? 'Disarm ' : 'Arm ') + t.name,
        onclick: () => HX.edit({ trackId: t.id, param: 'arm' }, !t.arm, (t.arm ? 'Disarm ' : 'Arm ') + t.name),
      }, '●');
      const monSel = h('select.rec-mon', {
        'aria-label': 'Input monitoring for ' + t.name,
        disabled: !R.ioReady('track_set_monitoring'),
        onchange: () => said(R.setMonitoring(t.id, monSel.value)),
      },
        ['input', 'auto', 'disk'].map((m) => h('option', { value: m, selected: (t.monitor || 'auto') === m },
          m === 'auto' ? 'Auto' : m === 'input' ? 'In' : 'Off')));
      const chkBtn = h('button.btn.sm', { type: 'button', onclick: () => R.checkTrackLevel(t.id) }, 'Check level');
      const adv = R.advice[t.id] ? h('span.rec-advice', null, R.advice[t.id]) : null;
      list.append(h('div.rec-track-row', { style: { '--c': t.color } },
        armBtn,
        h('span.rec-tname', null, t.name),
        h('span.rec-tinp', null, t.input || '—'),
        monSel,
        chkBtn,
        adv));
    });
    wrap.append(list);
    root.append(wrap);
  }
  R.render = render;

  HX.mountRecord = function () {
    root = HX.$('#viewRecord');
    refreshDisk();
    render();
  };

  HX.on('transport', () => {
    const recNow = !!(T.playing && T.rec);
    if (recNow && !R.wasRecording) {
      R.wasRecording = true;
      R.recStartMs = performance.now();
      R.recElapsedSec = 0;
      R.scanOffer = false;
      refreshDisk();
      render();
    } else if (!T.playing && R.wasRecording) {
      R.wasRecording = false;
      R.scanOffer = true;
      render();
    }
  });
  HX.on('session', () => {
    const ids = new Set(((S.session && S.session.tracks) || []).filter(Boolean).map((t) => String(t.id)));
    const keep = (obj) => { Object.keys(obj).forEach((k) => { if (!ids.has(k)) delete obj[k]; }); };
    keep(R.clipLatch); keep(R.advice); keep(R.checking);
    if (R.vscOn && Object.keys(R.vscSaved).some((id) => !ids.has(id))) { R.vscOn = false; R.vscSaved = {}; }
    if (R.wasRecording && !(T.playing && T.rec)) { R.wasRecording = false; R.recStartMs = 0; }
    if (root) render();
  });
  HX.on('param', (op) => { if (root && (op.param === 'arm' || op.param === 'monitor')) render(); });
  HX.on('cue-monitor', () => { if (root) render(); });
  HX.on('low-latency', () => { if (root) render(); });
  HX.on('recordFormat', () => { if (root) render(); });   // Settings -> Record changed: the note says the new format

  HX.onFrame((beat, dt, now) => {
    if (S.ui.view !== 'record' || !root) return;
    updateClock(beat, now);
    for (const id in bridgeRefs) {
      const r = bridgeRefs[id], t = HX.track(id);
      if (!t || !t.meter) continue;
      const m = meterOf(t);
      if (m.clip || m.pk > -0.1) R.clipLatch[id] = true;
      r.clipBtn.classList.toggle('on', !!R.clipLatch[id]);
      const pk = m.pk;
      const txt = pk < -70 ? '-∞' : (pk > 0 ? '+' : '') + pk.toFixed(1);
      if (r.pk.textContent !== txt) r.pk.textContent = txt;
      const cv = r.cv, w = cv.clientWidth, hh = cv.clientHeight;
      if (w > 0 && hh > 0) {
        let c = ctxs.get(cv);
        if (!c || cv._w !== w || cv._h !== hh) { c = HX.fitCanvas(cv, w, hh); ctxs.set(cv, c); cv._w = w; cv._h = hh; cv._ep = -1; }
        HX.drawMeterIfChanged(cv, c, w, hh, t.meter);
      }
    }
  });
})();
