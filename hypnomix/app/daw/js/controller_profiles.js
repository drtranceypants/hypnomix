/* HypnoDAW · Verified MIDI Hardware Controller Profile Registry & Blue-Hand Auto-Mapper
 * Exposes: window.HX.controllerProfiles
 *
 * Ships ONLY controller profiles whose default factory MIDI channel, CC numbers, and encoder
 * mode are verified against published manufacturer documentation or factory templates.
 * Any unlisted controller (or custom user template) is supported via 10-second Quick Learn.
 *
 * Design:
 *   - Hardware Knobs 1..8 auto-map to the active Custom Instrument / FX Rack's 8 Macros
 *     ("Blue Hand" focus-follow) with Pick-Up takeover so values never jump.
 *   - Optionally auto-maps DJ Mode (The Entrancer) and Dubstep Mode performance knobs on the
 *     same hardware surface (using dedicated faders/bank 2 when verified, or context-switched knobs).
 *   - Emits controllerAutoMapped events for Push 2/3 LCD updates when Push is connected.
 *
 * Strict CSP safe: pure JS state & HX.midiMap API calls, zero eval or HTML string injection.
 */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const LS_CUSTOM_PROFILES = 'hx.midi.customProfiles.v1';
  const LS_LAST_AUTOMAP = 'hx.midi.lastAutoMap.v1';

  /* ── DJ Mode & Dubstep Mode Canonical 8-Knob Performance Targets ── */
  const DJ_ENTRANCER_SLOTS = [
    { param: 'filter_pos',   label: 'DJ Filter',     min: -1, max: 1 },
    { param: 'filter_res',   label: 'DJ Resonance',  min: 0,  max: 1 },
    { param: 'filter_drift', label: 'DJ Drift',      min: 0,  max: 1 },
    { param: 'distortion',   label: 'DJ Grit',       min: 0,  max: 1 },
    { param: 'delay_mix',    label: 'DJ Delay',      min: 0,  max: 1 },
    { param: 'reverb_mix',   label: 'DJ Reverb',     min: 0,  max: 1 },
    { param: 'pump_depth',   label: 'DJ Pump',       min: 0,  max: 1 },
    { param: 'trance',       label: 'DJ Trance',     min: 0,  max: 1 },
  ];

  const DJ_DUBSTEP_SLOTS = [
    { param: 'wobble',     label: 'Dubstep Wobble',     min: 0, max: 1 },
    { param: 'wobble_res', label: 'Dubstep Res',        min: 0, max: 1 },
    { param: 'vowel',      label: 'Dubstep Vowel',      min: 0, max: 1 },
    { param: 'grit',       label: 'Dubstep Grit',       min: 0, max: 1 },
    { param: 'ott',        label: 'Dubstep OTT',        min: 0, max: 1 },
    { param: 'sub_weight', label: 'Dubstep Sub',        min: 0, max: 1 },
    { param: 'dub_delay',  label: 'Dubstep Dub Throw',  min: 0, max: 1 },
    { param: 'width',      label: 'Dubstep Width',      min: 0, max: 1 },
  ];

  /* ── Manufacturer-Verified MIDI Hardware Profiles (15 verified; unlisted gear uses Quick Learn) ── */
  const PROFILES = [
    {
      id: 'push3',
      name: 'Ableton Push 3',
      vendor: 'Ableton',
      match: /\bpush\s*3\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [71, 72, 73, 74, 75, 76, 77, 78],
      knobMode: 'rel_twos',
      faderCCs: [],
      hasLcd: true,
      hasMpe: true,
      hasPads: true,
      summary: '8 Touch Encoders (CC 71–78, relative 2s comp) · Live LCD · 64 MPE Pads',
    },
    {
      id: 'push2',
      name: 'Ableton Push 2',
      vendor: 'Ableton',
      match: /\bpush\s*2\b|\bableton\s*push\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [71, 72, 73, 74, 75, 76, 77, 78],
      knobMode: 'rel_twos',
      faderCCs: [],
      hasLcd: true,
      hasMpe: false,
      hasPads: true,
      summary: '8 Capacitive Encoders (CC 71–78, relative 2s comp) · USB LCD · 64 Pads',
    },
    {
      id: 'akai_mpk_mini',
      name: 'Akai MPK Mini (mk3 / Plus)',
      vendor: 'Akai',
      match: /\bmpk\s*mini\s*(mk\s*3|3|plus)\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [70, 71, 72, 73, 74, 75, 76, 77],
      knobMode: 'abs',
      faderCCs: [],
      hasLcd: false,
      hasMpe: false,
      hasPads: true,
      summary: '8 Knobs (Program 1 CC 70–77, Ch 1) · 8 Pads',
    },
    {
      id: 'akai_apc40_mk2',
      name: 'Akai APC40 mkII',
      vendor: 'Akai',
      match: /\bapc\s*40\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [16, 17, 18, 19, 20, 21, 22, 23],
      knobMode: 'abs',
      faderCCs: [48, 49, 50, 51, 52, 53, 54, 55],
      hasLcd: false,
      hasMpe: false,
      hasPads: true,
      summary: '8 Device Knobs (CC 16–23) + 8 Track Knobs (CC 48–55, Generic Mode)',
    },
    {
      id: 'akai_apc_mini',
      name: 'Akai APC Mini',
      vendor: 'Akai',
      match: /\bapc\s*mini\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [48, 49, 50, 51, 52, 53, 54, 55],
      knobMode: 'abs',
      faderCCs: [],
      hasLcd: false,
      hasMpe: false,
      hasPads: true,
      summary: '8 Track Faders (CC 48–55, Ch 1) · Clip Launch Grid',
    },
    {
      id: 'akai_mpd218',
      name: 'Akai MPD218',
      vendor: 'Akai',
      match: /\bmpd\s*218\b/i,
      channel: 0,
      knobCount: 6,
      knobCCs: [3, 9, 12, 13, 14, 15],
      knobMode: 'abs',
      faderCCs: [],
      hasLcd: false,
      hasMpe: false,
      hasPads: true,
      summary: '6 Q-Link Knobs (Preset 1 Bank A CC 3, 9, 12–15) · 16 Pads',
    },
    {
      id: 'arturia_minilab',
      name: 'Arturia MiniLab 3',
      vendor: 'Arturia',
      match: /\bminilab\s*3\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [74, 71, 76, 77, 93, 18, 19, 16],
      knobMode: 'abs',
      faderCCs: [82, 83, 85, 17],
      hasLcd: false,
      hasMpe: false,
      hasPads: true,
      summary: '8 Encoders (Arturia Mode) + 4 Faders (CC 82, 83, 85, 17) · 8 Pads',
    },
    {
      id: 'arturia_keylab',
      name: 'Arturia KeyLab Essential (mk2 / mk3)',
      vendor: 'Arturia',
      match: /\bkeylab\s*essential\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [74, 71, 76, 77, 93, 18, 19, 16],
      knobMode: 'abs',
      faderCCs: [73, 75, 79, 72, 80, 81, 82, 83],
      hasLcd: false,
      hasMpe: false,
      hasPads: true,
      summary: '8 Encoders + 8 Faders (Arturia / Analog Lab Mode) · 8 Pads',
    },
    {
      id: 'novation_launch_control',
      name: 'Novation Launch Control XL',
      vendor: 'Novation',
      match: /\blaunch\s*control\s*xl\b/i,
      channel: 8,
      knobCount: 8,
      knobCCs: [13, 14, 15, 16, 17, 18, 19, 20],
      knobMode: 'abs',
      faderCCs: [77, 78, 79, 80, 81, 82, 83, 84],
      hasLcd: false,
      hasMpe: false,
      hasPads: true,
      summary: 'Factory Template 1 (Ch 9): Send A Knobs (CC 13–20) + Faders (CC 77–84)',
    },
    {
      id: 'ni_komplete_kontrol',
      name: 'NI Komplete Kontrol (MIDI Mode)',
      vendor: 'NI',
      match: /\bkomplete\s*kontrol\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [14, 15, 16, 17, 18, 19, 20, 21],
      knobMode: 'abs',
      faderCCs: [],
      hasLcd: true,
      hasMpe: false,
      hasPads: false,
      summary: '8 Knobs (MIDI Mode Page 1 CC 14–21, Ch 1)',
    },
    {
      id: 'ni_maschine',
      name: 'NI Maschine (MIDI Mode)',
      vendor: 'NI',
      match: /\bmaschine\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [14, 15, 16, 17, 18, 19, 20, 21],
      knobMode: 'abs',
      faderCCs: [],
      hasLcd: true,
      hasMpe: false,
      hasPads: true,
      summary: '8 Knobs (Controller Editor Default CC 14–21, Ch 1) · 16 Pads',
    },
    {
      id: 'korg_nanokontrol2',
      name: 'Korg nanoKONTROL2 (CC Mode)',
      vendor: 'Korg',
      match: /\bnanokontrol\s*2?\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [16, 17, 18, 19, 20, 21, 22, 23],
      knobMode: 'abs',
      faderCCs: [0, 1, 2, 3, 4, 5, 6, 7],
      hasLcd: false,
      hasMpe: false,
      hasPads: false,
      summary: '8 Knobs (CC 16–23 → Synth Macros) + 8 Sliders (CC 0–7 → DJ Mode)',
    },
    {
      id: 'xtouch_mini',
      name: 'X-Touch Mini (Layer A)',
      vendor: 'X-Touch',
      match: /\bx[- ]?touch\s*mini\b/i,
      channel: 10,
      knobCount: 8,
      knobCCs: [1, 2, 3, 4, 5, 6, 7, 8],
      knobMode: 'abs',
      faderCCs: [],
      hasLcd: false,
      hasMpe: false,
      hasPads: true,
      summary: '8 LED-Ring Encoders (Standard Mode Layer A CC 1–8, Ch 11)',
    },
    {
      id: 'djtt_twister',
      name: 'MIDI Fighter Twister',
      vendor: 'DJ TechTools',
      match: /\b(midi\s*fighter\s*twister|twister)\b/i,
      channel: 0,
      knobCount: 16,
      knobCCs: [0, 1, 2, 3, 4, 5, 6, 7],
      knobMode: 'abs',
      faderCCs: [8, 9, 10, 11, 12, 13, 14, 15],
      hasLcd: false,
      hasMpe: false,
      hasPads: false,
      summary: '16 RGB Push-Encoders (Bank 1 Ch 1: Top 8 = CC 0–7, Bottom 8 = CC 8–15)',
    },
    {
      id: 'mackie_mcu',
      name: 'Mackie Control Universal (MCU)',
      vendor: 'Mackie / Standard',
      match: /\b(mackie\s*control|mcu\s*pro)\b/i,
      channel: 0,
      knobCount: 8,
      knobCCs: [16, 17, 18, 19, 20, 21, 22, 23],
      knobMode: 'rel_signed',
      faderCCs: [],
      hasLcd: true,
      hasMpe: false,
      hasPads: false,
      summary: '8 V-Pots (Ch 1 CC 16–23, relative signed bit)',
    },
  ];

  const PROFILE_BY_ID = {};
  PROFILES.forEach((p) => { PROFILE_BY_ID[p.id] = p; });

  function readCustomProfiles() {
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return [];
      const raw = localStorage.getItem(LS_CUSTOM_PROFILES);
      const arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr.filter((x) => x && x.id && Array.isArray(x.knobCCs)) : [];
    } catch (_) {
      return [];
    }
  }

  function saveCustomProfile(prof) {
    const all = readCustomProfiles().filter((p) => p.id !== prof.id);
    all.push(prof);
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        localStorage.setItem(LS_CUSTOM_PROFILES, JSON.stringify(all));
      }
    } catch (_) {}
    return prof;
  }

  function matchPortName(portName) {
    const nm = String(portName || '').trim();
    if (!nm) return null;
    const customs = readCustomProfiles();
    for (let i = 0; i < customs.length; i++) {
      if (customs[i].portName && customs[i].portName.toLowerCase() === nm.toLowerCase()) {
        return customs[i];
      }
    }
    for (let i = 0; i < PROFILES.length; i++) {
      if (PROFILES[i].match.test(nm)) return PROFILES[i];
    }
    return null;
  }

  function listProfiles() {
    return PROFILES.map((p) => ({
      id: p.id,
      name: p.name,
      vendor: p.vendor,
      channel: p.channel,
      knobCount: p.knobCount,
      knobCCs: p.knobCCs.slice(),
      faderCCs: (p.faderCCs || []).slice(),
      knobMode: p.knobMode,
      hasLcd: !!p.hasLcd,
      hasMpe: !!p.hasMpe,
      hasPads: !!p.hasPads,
      summary: p.summary,
    })).concat(readCustomProfiles());
  }

  function detectConnected() {
    const detected = [];
    const seen = new Set();

    // 1. Check Push bridge status if available
    try {
      const cc = HX.controllerCompanion;
      const pushState = (cc && typeof cc.getPushState === 'function') ? cc.getPushState() : null;
      if (pushState && pushState.connected) {
        const pid = /push\s*2/i.test(String(pushState.model || '')) ? 'push2' : 'push3';
        seen.add(pid);
        detected.push({
          portId: 'bridge:' + pid,
          portName: pushState.model || PROFILE_BY_ID[pid].name,
          profile: PROFILE_BY_ID[pid],
          matched: true,
          connected: true,
        });
      }
    } catch (_) {}

    // 2. Check Web MIDI ports via HX.midiMap
    try {
      const mm = HX.midiMap;
      const ports = mm && typeof mm.getPorts === 'function' ? mm.getPorts() : [];
      const list = Array.isArray(ports) ? ports : (ports && Array.isArray(ports.inputs) ? ports.inputs : []);
      list.forEach((pt) => {
        if (!pt) return;
        const pname = String(pt.name || pt.portName || '').trim();
        if (!pname) return;
        const prof = matchPortName(pname);
        const key = prof ? prof.id : ('generic:' + pname.toLowerCase());
        if (seen.has(key)) return;
        seen.add(key);
        detected.push({
          portId: String(pt.id || pname),
          portName: pname,
          profile: prof || null,
          matched: !!prof,
          connected: true,
          needsQuickLearn: !prof,
        });
      });
    } catch (_) {}

    return detected;
  }

  function _clearAutoBindings(mm, groupTag) {
    if (!mm || typeof mm.listBindings !== 'function' || typeof mm.removeBinding !== 'function') return;
    const existing = mm.listBindings() || [];
    existing.forEach((b) => {
      if (b && b.id && String(b.label || '').indexOf(groupTag) >= 0) {
        try { mm.removeBinding(b.id); } catch (_) {}
      }
    });
  }

  function autoMapController(opts) {
    const o = opts || {};
    const mm = HX.midiMap;
    const customList = readCustomProfiles();
    let prof = o.profile || (o.profileId && (PROFILE_BY_ID[o.profileId] || customList.find((x) => x.id === o.profileId)));
    if (!prof && o.portName) prof = matchPortName(o.portName);
    if (!prof) {
      const conn = detectConnected();
      const matchedConn = conn.find((c) => c && c.profile);
      if (matchedConn) prof = matchedConn.profile;
    }
    if (!prof) {
      prof = PROFILE_BY_ID.push3;
    }

    const ch = Number.isInteger(prof.channel) ? prof.channel : 0;
    const mode = prof.knobMode || 'abs';
    const mapMacros = o.mapMacros !== false;
    const mapDj = o.mapDj !== false;
    const djRack = o.djRack === 'dubstep' ? 'dubstep' : 'entrancer';
    const trackId = o.trackId != null ? String(o.trackId) : 'focused';
    const devIdx = Number.isInteger(o.deviceIndex) ? o.deviceIndex : 0;
    const macros = Array.isArray(o.macros) && o.macros.length ? o.macros : [
      { index: 0, name: 'Macro 1' }, { index: 1, name: 'Macro 2' },
      { index: 2, name: 'Macro 3' }, { index: 3, name: 'Macro 4' },
      { index: 4, name: 'Macro 5' }, { index: 5, name: 'Macro 6' },
      { index: 6, name: 'Macro 7' }, { index: 7, name: 'Macro 8' },
    ];

    // Enable Pick-Up takeover so switching between Synth and DJ Mode never jumps parameters
    const takeover = o.takeover || 'pickup';
    if (mm && typeof mm.setTakeoverMode === 'function') {
      try { mm.setTakeoverMode(takeover); } catch (_) {}
    }

    const createdMacro = [];
    const createdDj = [];

    if (mm && typeof mm.addBinding === 'function') {
      if (mapMacros) {
        _clearAutoBindings(mm, '[Auto-Macro]');
        const ccs = Array.isArray(prof.knobCCs) ? prof.knobCCs : [];
        for (let i = 0; i < Math.min(8, ccs.length, macros.length); i++) {
          const m = macros[i] || { index: i, name: 'Macro ' + (i + 1) };
          const mIdx = (m.index != null && Number.isFinite(Number(m.index))) ? Number(m.index) : i;
          const label = (m.name || ('Macro ' + (i + 1))) + ' [Auto-Macro]';
          const b = mm.addBinding({
            type: 'cc',
            ch: ch,
            num: ccs[i],
            targetKind: 'macro',
            trackId: trackId,
            key: [devIdx, mIdx],
            param: 'macro:' + mIdx,
            label: label,
            mode: mode,
            min: 0,
            max: 1,
          });
          if (b) createdMacro.push(b);
        }
      }

      if (mapDj) {
        _clearAutoBindings(mm, '[Auto-DJ]');
        const djSlots = djRack === 'dubstep' ? DJ_DUBSTEP_SLOTS : DJ_ENTRANCER_SLOTS;
        const djCCs = (Array.isArray(prof.faderCCs) && prof.faderCCs.length >= 4)
          ? prof.faderCCs
          : (Array.isArray(prof.knobCCs) ? prof.knobCCs : []);
        const djMode = (Array.isArray(prof.faderCCs) && prof.faderCCs.length >= 4) ? 'abs' : mode;
        for (let i = 0; i < Math.min(djSlots.length, djCCs.length); i++) {
          const slot = djSlots[i];
          const b = mm.addBinding({
            type: 'cc',
            ch: ch,
            num: djCCs[i],
            targetKind: 'dj',
            trackId: djRack,
            param: slot.param,
            label: slot.label + ' [Auto-DJ]',
            mode: djMode,
            min: slot.min,
            max: slot.max,
          });
          if (b) createdDj.push(b);
        }
      }

      if (typeof mm.syncMappedBadges === 'function') {
        try { mm.syncMappedBadges(); } catch (_) {}
      }
    }

    if (typeof HX.emit === 'function') {
      HX.emit('controllerAutoMapped', {
        profileId: prof.id,
        profileName: prof.name,
        hasLcd: !!prof.hasLcd,
        macros: macros.slice(0, 8),
        djRack: djRack,
        macroCount: createdMacro.length,
        djCount: createdDj.length,
      });
    }

    const summary = {
      ok: true,
      profileId: prof.id,
      profileName: prof.name,
      vendor: prof.vendor,
      channel: ch,
      takeover: takeover,
      macroBindings: createdMacro.length,
      djBindings: createdDj.length,
      djRack: djRack,
      hasLcd: !!prof.hasLcd,
      usesDedicatedDjBank: Array.isArray(prof.faderCCs) && prof.faderCCs.length >= 4,
      mappedAt: Date.now(),
    };
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        localStorage.setItem(LS_LAST_AUTOMAP, JSON.stringify(summary));
      }
    } catch (_) {}
    return summary;
  }

  /* ── 10-Second Quick Learn for Any Unlisted MIDI Controller ── */
  let activeQuickLearn = null;

  function stopQuickLearn() {
    if (activeQuickLearn && activeQuickLearn.cleanup) {
      try { activeQuickLearn.cleanup(); } catch (_) {}
    }
    activeQuickLearn = null;
  }

  function startQuickLearn(portName, opts) {
    stopQuickLearn();
    const o = opts || {};
    const targetCount = Math.max(1, Math.min(8, Number(o.count) || 8));
    const captured = [];
    let learnedChannel = 0;

    function finish() {
      const nm = String(portName || 'Custom MIDI Controller').trim();
      const prof = saveCustomProfile({
        id: 'custom_' + nm.toLowerCase().replace(/[^a-z0-9]+/g, '_').slice(0, 24),
        name: nm + ' (Learned)',
        portName: nm,
        vendor: 'User Learned',
        channel: learnedChannel,
        knobCount: captured.length,
        knobCCs: captured.slice(),
        knobMode: 'abs',
        faderCCs: [],
        hasLcd: false,
        hasMpe: false,
        hasPads: false,
        summary: captured.length + ' learned knobs (CC ' + captured.join(', ') + ')',
        custom: true,
      });
      stopQuickLearn();
      const mapRes = autoMapController({
        profile: prof,
        macros: o.macros,
        mapMacros: o.mapMacros !== false,
        mapDj: o.mapDj !== false,
        djRack: o.djRack || 'entrancer',
      });
      if (typeof o.onDone === 'function') o.onDone({ profile: prof, autoMap: mapRes });
      return prof;
    }

    function onCc(ch, ccNum) {
      if (captured.indexOf(ccNum) >= 0) return;
      if (captured.length === 0) learnedChannel = Number(ch) || 0;
      captured.push(Number(ccNum));
      if (typeof o.onProgress === 'function') {
        o.onProgress(captured.length, targetCount, ccNum);
      }
      if (captured.length >= targetCount) {
        finish();
      }
    }

    // Subscribe to both 'midi-activity' (emitted by HX.midiMap) and 'midiMessage'
    const unsubs = [];
    if (typeof HX.on === 'function') {
      const u1 = HX.on('midi-activity', (msg) => {
        if (!msg) return;
        const stByte = Number(msg.status);
        if ((stByte & 0xf0) === 0xb0 && Number.isFinite(Number(msg.d1))) {
          onCc(Number(msg.ch) || (stByte & 0x0f), Number(msg.d1));
        }
      });
      if (typeof u1 === 'function') unsubs.push(u1);
      const u2 = HX.on('midiMessage', (msg) => {
        if (!msg) return;
        if (msg.type === 'cc' && Number.isFinite(Number(msg.num))) {
          onCc(msg.ch || 0, Number(msg.num));
        }
      });
      if (typeof u2 === 'function') unsubs.push(u2);
    }

    activeQuickLearn = {
      portName: portName,
      targetCount: targetCount,
      captured: captured,
      feedCc: onCc,
      finishEarly: () => (captured.length ? finish() : (stopQuickLearn(), null)),
      cleanup: () => {
        unsubs.forEach((fn) => { try { fn(); } catch (_) {} });
      },
    };
    return activeQuickLearn;
  }

  HX.controllerProfiles = {
    PROFILES: PROFILES,
    DJ_ENTRANCER_SLOTS: DJ_ENTRANCER_SLOTS,
    DJ_DUBSTEP_SLOTS: DJ_DUBSTEP_SLOTS,
    listProfiles: listProfiles,
    matchPortName: matchPortName,
    detectConnected: detectConnected,
    autoMapController: autoMapController,
    startQuickLearn: startQuickLearn,
    stopQuickLearn: stopQuickLearn,
    readCustomProfiles: readCustomProfiles,
    saveCustomProfile: saveCustomProfile,
  };
})();
