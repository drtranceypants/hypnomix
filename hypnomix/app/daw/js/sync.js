/* HypnoMix · Sync Bar (Ableton Link & MIDI Clock UI):
   - Link toggle in the transport bar showing peer count ("Link" / "Link (N)")
   - Start/Stop Sync toggle (default off)
   - MIDI Clock & Sync popover: Send MIDI Clock + output port picker (midi_clock_send),
     Sync Source (Internal, MIDI Clock, Ableton Link) + input port picker (transport_set_sync_source)
   Every control is gated on the engine's tools/list (hidden when link_get_state /
   transport_set_sync_source / midi_clock_send are absent; supported in Demo mode via mock.js). */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;

  const SYNC_SOURCES = [
    { value: 'internal', label: 'Internal' },
    { value: 'midi_clock', label: 'MIDI Clock' },
    { value: 'mtc', label: 'MIDI Timecode (MTC)' },
    { value: 'ltc', label: 'Linear Timecode (LTC)' },
    { value: 'link', label: 'Ableton Link' },
  ];

  const state = {
    linkEnabled: false,
    startStopSync: false,
    peers: 0,
    linkTempo: null,
    midiClockSend: false,
    midiClockOutputPort: '',
    syncSource: 'internal',
    syncInputPort: '',
    midiInputs: [],
    midiOutputs: [],
  };

  let linkBtn = null, ssBtn = null, syncBtn = null, syncPop = null, pollTimer = null;

  function hasTool(name) {
    if (HX.mcp && HX.mcp.connected) {
      return Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes(name);
    }
    return !!HX.mockSyncTools;
  }

  function callTool(name, args, opts) {
    if (HX.mcp && HX.mcp.connected) return HX.mcp.call(name, args || {}, opts);
    if (HX.mockSyncTools) {
      if (!(opts && opts.quiet) && HX.log) HX.log('mock', name + ' ' + JSON.stringify(args || {}));
      return HX.mockSyncTools.call(name, args || {});
    }
    return Promise.reject(new Error('Sync tool unavailable: ' + name));
  }

  function normalizePorts(list) {
    if (!Array.isArray(list)) return [];
    return list.map((p, i) => {
      if (typeof p === 'string') return { id: p, name: p };
      const id = String(p.id || p.port || p.name || ('port-' + (i + 1)));
      const name = String(p.name || p.pretty_name || p.port || id);
      return { id, name };
    });
  }

  function stopPoll() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }

  /* one link_get_state at a time (a slow engine answered later than the 2 s poll, and reads piled up), and a read
     that was asked before a change went out never writes the old state back over it (the Link button flicked off
     and on again) */
  let linkReading = null, linkWrites = 0, popOpening = false;
  async function linkWrite(fn) {
    linkWrites++;
    try { return await fn(); } finally { linkWrites++; }
  }

  function startPoll() {
    stopPoll();
    if (!(HX.mcp && HX.mcp.connected) || !S.canLink() || !state.linkEnabled) return;
    pollTimer = setInterval(() => {
      if (!(HX.mcp && HX.mcp.connected) || !state.linkEnabled) { stopPoll(); return; }
      if (typeof document !== 'undefined' && document.hidden) return;   // nobody is looking: the peer count waits
      S.refresh().catch(() => {});
    }, 2000);
    if (pollTimer && typeof pollTimer.unref === 'function') pollTimer.unref();
  }

  let _closeSyncPopListeners = null;
  function closePopover() {
    if (_closeSyncPopListeners) { _closeSyncPopListeners(); _closeSyncPopListeners = null; }
    if (syncPop) {
      if (typeof syncPop.remove === 'function') syncPop.remove();
      else if (syncPop.parentNode && typeof syncPop.parentNode.removeChild === 'function') syncPop.parentNode.removeChild(syncPop);
      syncPop = null;
    }
  }

  /* The Link switches are settings: every place that turns them writes the same saved value (the button in the
     transport, the popover, Settings), and an engine that starts anew gets it once. */
  let linkPushed = false;
  function saveSwitch(key, on) {
    const st = HX.settings;
    if (!(HX.mcp && HX.mcp.connected) || !st || !st.get || !st.set || !!st.get('midi', key, false) === on) return;
    Promise.resolve(st.set('midi', key, on)).catch(() => {});
  }

  const S = (HX.sync = {
    state,
    SYNC_SOURCES,
    hasTool,
    canLink: () => hasTool('link_get_state'),
    canStartStopSync: () => hasTool('link_get_state') && hasTool('link_set_start_stop_sync'),
    canLinkTempo: () => hasTool('link_get_state') && hasTool('link_set_tempo'),
    canMidiClockSend: () => hasTool('midi_clock_send'),
    canSyncSource: () => hasTool('transport_set_sync_source'),
    canSyncPopover: () => S.canLink() || S.canMidiClockSend() || S.canSyncSource(),

    applyLinkState(res) {
      if (!res || typeof res !== 'object') return;
      if (typeof res.enabled === 'boolean') state.linkEnabled = res.enabled;
      const ss = res.startStopSync !== undefined ? res.startStopSync : res.start_stop_sync;
      if (typeof ss === 'boolean') state.startStopSync = ss;
      const peers = res.peers !== undefined ? res.peers : (res.num_peers !== undefined ? res.num_peers : res.peerCount);
      if (typeof peers === 'number' && isFinite(peers)) state.peers = Math.max(0, Math.floor(peers));
      const tempo = res.tempo !== undefined ? res.tempo : res.bpm;
      if (typeof tempo === 'number' && isFinite(tempo) && tempo >= 20 && tempo <= 999) state.linkTempo = tempo;
      S.syncUI();
    },

    async refresh() {
      if (!S.canLink()) return null;
      if (linkReading) return linkReading;
      const seq = linkWrites;
      const reading = (linkReading = (async () => {
        const res = await callTool('link_get_state', {}, { quiet: true });
        if (seq === linkWrites) S.applyLinkState(res);
        return res;
      })());
      try { return await reading; } finally { if (linkReading === reading) linkReading = null; }
    },

    async refreshPorts() {
      let res = null;
      if (HX.mcp && HX.mcp.connected) {
        if (hasTool('midi_ports_list')) {
          res = await callTool('midi_ports_list', {}, { quiet: true }).catch(() => null);
        }
      } else if (HX.mockSyncTools) {
        res = await callTool('midi_ports_list', {}, { quiet: true }).catch(() => null);
      }
      if (res && typeof res === 'object') {
        const rawInputs = res.inputs || (Array.isArray(res.ports) ? res.ports.filter((p) => !p || p.direction !== 'output') : []);
        const rawOutputs = res.outputs || (Array.isArray(res.ports) ? res.ports.filter((p) => !p || p.direction !== 'input') : []);
        state.midiInputs = normalizePorts(rawInputs);
        state.midiOutputs = normalizePorts(rawOutputs);
      }
      return { inputs: state.midiInputs, outputs: state.midiOutputs };
    },

    async setLinkEnabled(enabled) {
      if (!S.canLink() || !hasTool('link_set_enabled')) return null;
      const next = !!enabled;
      const res = await linkWrite(() => callTool('link_set_enabled', { enabled: next }));
      state.linkEnabled = next;
      if (!next) state.peers = 0;
      S.applyLinkState(res);
      saveSwitch('link_enabled', next);
      if (state.linkEnabled) startPoll(); else stopPoll();
      return res;
    },

    /* a saved "Ableton Link: on" reaches a newly connected engine once (it starts with Link off) */
    async applySavedLink() {
      const st = HX.settings;
      if (linkPushed || !(HX.mcp && HX.mcp.connected) || !S.canLink() || !st || !st.get || !st.get('midi', 'link_enabled', false)) return;
      linkPushed = true;
      if (st.get('midi', 'link_start_stop', false)) await S.setStartStopSync(true);
      await S.setLinkEnabled(true);
    },

    async setStartStopSync(enabled) {
      if (!S.canStartStopSync()) return null;
      const next = !!enabled;
      const res = await linkWrite(() => callTool('link_set_start_stop_sync', { enabled: next }));
      state.startStopSync = next;
      S.applyLinkState(res);
      saveSwitch('link_start_stop', next);
      return res;
    },

    async setLinkTempo(bpm) {
      if (!S.canLinkTempo()) return null;
      const v = Number(bpm);
      if (!isFinite(v) || v < 20 || v > 999) return null;
      const res = await linkWrite(() => callTool('link_set_tempo', { bpm: Math.round(v * 100) / 100 }));
      S.applyLinkState(res);
      return res;
    },

    async setMidiClockSend(enabled, port) {
      if (!S.canMidiClockSend()) return null;
      const args = { enabled: !!enabled };
      const p = port !== undefined ? String(port || '') : state.midiClockOutputPort;
      if (p) args.port = p;
      const res = await callTool('midi_clock_send', args);
      state.midiClockSend = !!enabled;
      if (port !== undefined) state.midiClockOutputPort = p;
      S.syncUI();
      return res;
    },

    async setSyncSource(source, port) {
      if (!S.canSyncSource()) return null;
      const src = String(source || 'internal');
      if (!SYNC_SOURCES.some((s) => s.value === src)) return null;
      const args = { source: src };
      const p = port !== undefined ? String(port || '') : state.syncInputPort;
      if (p) args.port = p;
      const res = await callTool('transport_set_sync_source', args);
      state.syncSource = src;
      if (port !== undefined) state.syncInputPort = p;
      S.syncUI();
      return res;
    },

    linkLabel() {
      return state.linkEnabled && state.peers > 0 ? ('Link (' + state.peers + ')') : 'Link';
    },

    syncUI() {
      const showLink = S.canLink();
      const showSS = S.canStartStopSync();
      const showPop = S.canSyncPopover();

      if (linkBtn) {
        linkBtn.hidden = !showLink;
        linkBtn.textContent = S.linkLabel();
        linkBtn.classList.toggle('on', !!state.linkEnabled);
        linkBtn.setAttribute('aria-pressed', state.linkEnabled ? 'true' : 'false');
      }
      if (ssBtn) {
        ssBtn.hidden = !showSS;
        ssBtn.classList.toggle('on', !!state.startStopSync);
        ssBtn.setAttribute('aria-pressed', state.startStopSync ? 'true' : 'false');
      }
      if (syncBtn) {
        syncBtn.hidden = !showPop;
        const active = !!(state.midiClockSend || state.syncSource !== 'internal' || state.linkEnabled);
        syncBtn.classList.toggle('on', active);
      }
      if (!showPop) closePopover();
    },

    closePopover,

    async openPopover() {
      if (syncPop) { closePopover(); return; }
      if (!S.canSyncPopover()) return;
      if (popOpening) return;          // a second click while the ports are read: it used to build a second popover that nothing could close
      popOpening = true;
      try {
        await S.refreshPorts().catch(() => {});
        if (S.canLink()) await S.refresh().catch(() => {});
      } finally { popOpening = false; }
      if (syncPop) closePopover();

      const anchor = syncBtn || linkBtn;
      const r = anchor && anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : { bottom: 40, left: 260 };
      const children = [h('b', { style: { color: 'var(--tx0)' } }, 'MIDI Clock & Sync')];

      if (S.canLink()) {
        const linkChk = h('input', { type: 'checkbox', 'aria-label': 'Enable Ableton Link' });
        linkChk.checked = !!state.linkEnabled;
        const peerSpan = h('span.num', { text: state.peers + (state.peers === 1 ? ' peer' : ' peers') });
        linkChk.addEventListener('change', () => {
          S.setLinkEnabled(linkChk.checked).then(() => {
            peerSpan.textContent = state.peers + (state.peers === 1 ? ' peer' : ' peers');
          }).catch((e) => {
            linkChk.checked = !!state.linkEnabled;
            if (HX.toast) HX.toast(e.message);
          });
        });
        children.push(h('label.row.left', null, linkChk, ' Ableton Link ', peerSpan));

        if (S.canStartStopSync()) {
          const ssChk = h('input', { type: 'checkbox', 'aria-label': 'Start/Stop Sync' });
          ssChk.checked = !!state.startStopSync;
          ssChk.addEventListener('change', () => {
            S.setStartStopSync(ssChk.checked).catch((e) => {
              ssChk.checked = !!state.startStopSync;
              if (HX.toast) HX.toast(e.message);
            });
          });
          children.push(h('label.row.left', null, ssChk, ' Start/Stop Sync'));
        }
      }

      if (S.canMidiClockSend()) {
        const sendChk = h('input', { type: 'checkbox', id: 'syncSendClock', 'aria-label': 'Send MIDI Clock' });
        sendChk.checked = !!state.midiClockSend;
        const outSel = h('select', { id: 'syncOutPort', 'aria-label': 'MIDI Clock output port' },
          [h('option', { value: '', text: 'All MIDI outputs' })].concat(
            state.midiOutputs.map((p) => h('option', { value: p.id, text: p.name }))
          ));
        outSel.value = state.midiClockOutputPort || '';
        sendChk.addEventListener('change', () => {
          S.setMidiClockSend(sendChk.checked, outSel.value).catch((e) => {
            sendChk.checked = !!state.midiClockSend;
            if (HX.toast) HX.toast(e.message);
          });
        });
        outSel.addEventListener('change', () => {
          S.setMidiClockSend(sendChk.checked, outSel.value).catch((e) => {
            outSel.value = state.midiClockOutputPort || '';
            if (HX.toast) HX.toast(e.message);
          });
        });
        children.push(
          h('label.row.left', null, sendChk, ' Send MIDI Clock'),
          h('div.row.left', null, h('span', null, 'Out port'), outSel)
        );
      }

      if (S.canSyncSource()) {
        const srcSel = h('select', { id: 'syncSourceSel', 'aria-label': 'Sync Source' },
          SYNC_SOURCES.map((o) => h('option', { value: o.value, text: o.label })));
        srcSel.value = state.syncSource || 'internal';
        const inSel = h('select', { id: 'syncInPort', 'aria-label': 'MIDI Clock input port' },
          [h('option', { value: '', text: 'Default MIDI input' })].concat(
            state.midiInputs.map((p) => h('option', { value: p.id, text: p.name }))
          ));
        inSel.value = state.syncInputPort || '';
        const updateInEnabled = () => { inSel.disabled = !(srcSel.value === 'midi_clock' || srcSel.value === 'mtc' || srcSel.value === 'ltc'); };
        updateInEnabled();
        srcSel.addEventListener('change', () => {
          updateInEnabled();
          S.setSyncSource(srcSel.value, inSel.value).catch((e) => {
            srcSel.value = state.syncSource || 'internal';
            updateInEnabled();
            if (HX.toast) HX.toast(e.message);
          });
        });
        inSel.addEventListener('change', () => {
          S.setSyncSource(srcSel.value, inSel.value).catch((e) => {
            inSel.value = state.syncInputPort || '';
            if (HX.toast) HX.toast(e.message);
          });
        });
        children.push(
          h('div.row.left', null, h('span', null, 'Sync source'), srcSel),
          h('div.row.left', null, h('span', null, 'In port'), inSel)
        );
      }

      children.push(h('div.row', null, h('button.btn', { type: 'button', onclick: closePopover }, 'Close')));

      syncPop = h('div.connect-pop.sync-pop', {
        role: 'dialog',
        'aria-label': 'MIDI Clock and Sync settings',
        style: { top: (r.bottom + 6) + 'px', left: Math.max(8, r.left - 120) + 'px', width: '270px' },
      }, ...children);
      document.body.append(syncPop);
      if (typeof document !== 'undefined' && document.addEventListener) {
        const onKey = (ev) => {
          if (ev.key === 'Escape' && syncPop) {
            ev.preventDefault();
            ev.stopPropagation();
            closePopover();
            if (syncBtn && syncBtn.focus) syncBtn.focus();
          }
        };
        const onOut = (ev) => {
          if (syncPop && (!syncPop.contains || !syncPop.contains(ev.target)) && ev.target !== syncBtn && ev.target !== linkBtn) {
            closePopover();
          }
        };
        _closeSyncPopListeners = () => {
          if (document.removeEventListener) {
            document.removeEventListener('keydown', onKey, true);
            document.removeEventListener('pointerdown', onOut);
          }
        };
        document.addEventListener('keydown', onKey, true);
        setTimeout(() => { if (syncPop) document.addEventListener('pointerdown', onOut); }, 0);
      }
      return syncPop;
    },

    mountTransport() {
      linkBtn = HX.$ && HX.$('#btnLink');
      ssBtn = HX.$ && HX.$('#btnLinkStartStop');
      syncBtn = HX.$ && HX.$('#btnSyncOpts');
      if (linkBtn) {
        linkBtn.addEventListener('click', () => {
          S.setLinkEnabled(!state.linkEnabled).catch((e) => HX.toast && HX.toast(e.message));
        });
      }
      if (ssBtn) {
        ssBtn.addEventListener('click', () => {
          S.setStartStopSync(!state.startStopSync).catch((e) => HX.toast && HX.toast(e.message));
        });
      }
      if (syncBtn) {
        syncBtn.addEventListener('click', () => {
          S.openPopover().catch((e) => HX.toast && HX.toast(e.message));
        });
      }
      S.syncUI();
      if (HX.on) {
        let clockPushed = false;
        HX.on('live', () => {
          S.syncUI();
          /* a saved "Send MIDI Clock: On" (seeded by settings.js) reaches a newly connected engine once */
          const conn = !!(HX.mcp && HX.mcp.connected);
          if (!conn) clockPushed = linkPushed = false;
          else if (!clockPushed && state.midiClockSend && S.canMidiClockSend()) {
            clockPushed = true;
            S.setMidiClockSend(true).catch(() => {});
          }
          if (HX.mcp && HX.mcp.connected && S.canLink()) {
            S.refresh().then(() => { if (state.linkEnabled) startPoll(); return S.applySavedLink(); }).catch(() => {});
          } else {
            stopPoll();
          }
        });
        HX.on('session', () => S.syncUI());
      }
    },
  });
})();
