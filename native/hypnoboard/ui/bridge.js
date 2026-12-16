/* HypnoBoard — host bridge + standalone mock engine.
 *
 * Native (plugin WKWebView): UI → host via window.webkit.messageHandlers.hb,
 * host → UI via window.__hbSetBoardState / __hbSetPresets / __hbTelemetry.
 * Board state may carry `pickup` (0..10, see HB.PICKUPS); the UI sends
 * setGlobal {key:'pickup', value} when the rail's pickup selector changes.
 * File loaders (NAM Neural Rig): UI sends pickFile {slot, kind:'nam'|'ir'} or
 * clearFile {slot, kind}; the host answers window.__hbFileLoaded({slot, kind, name, ok})
 * and may also carry slots[id].files = {nam, ir} in board state.
 * Tuner: setGlobal {key:'tunerMute', value:true|false} mutes the output while tuning.
 * Standalone (Chrome file:// or http://): a mock engine synthesises realistic
 * meter / tuner / CPU telemetry from the current board so the UI can be
 * exercised and screenshotted without the DSP.
 * Message shapes are documented in native/hypnoboard/src/BRIDGE_CONTRACT.md.
 */
(function () {
  'use strict';
  const HB = (window.HB = window.HB || {});

  function handler() {
    const w = window.webkit;
    return w && w.messageHandlers && w.messageHandlers.hb ? w.messageHandlers.hb : null;
  }

  const listeners = { state: [], presets: [], telemetry: [], catalog: [], file: [] };

  HB.bridge = {
    native: !!handler(),
    log: [],
    send: function (type, payload) {
      const msg = Object.assign({ type: type }, payload || {});
      const h = handler();
      if (h) {
        try { h.postMessage(msg); } catch (e) { /* host gone (editor closing) */ }
      } else {
        if (HB.bridge.log.length > 200) HB.bridge.log.shift();
        HB.bridge.log.push(msg);
        HB.mock.onMessage(msg);
      }
    },
    on: function (evt, fn) { (listeners[evt] || []).push(fn); },
  };

  function emit(evt, data) {
    (listeners[evt] || []).forEach(function (fn) {
      try { fn(data); } catch (e) { console.error('[HypnoBoard] ' + evt + ' handler failed', e); }
    });
  }

  function parse(x) {
    if (typeof x === 'string') { try { return JSON.parse(x); } catch (e) { return null; } }
    return x;
  }

  window.__hbSetBoardState = function (s) { s = parse(s); if (s) emit('state', s); };
  window.__hbSetPresets = function (p) { p = parse(p); if (p) emit('presets', p); };
  window.__hbSetCatalog = function (c) { c = parse(c); if (c) emit('catalog', c); };
  /* Reply to pickFile / loadNamFile / loadIrFile: {slot, kind, name, ok, error?, cancelled?}.
   * Hosts call either __hbAssetResult (v3 contract) or the older __hbFileLoaded; both feed
   * the same 'file' event. ok:false with no error (or cancelled:true) = the dialog was
   * cancelled; ok:true with an empty name = the file was unloaded. A host that calls both
   * for one load is de-duplicated so the user sees one toast. */
  let lastFile = '', lastFileT = 0;
  function fileResult(f) {
    f = parse(f);
    if (!f || typeof f !== 'object') return;
    const r = { slot: f.slot | 0, kind: String(f.kind || ''), ok: f.ok !== false, name: f.name || '', error: f.cancelled ? '' : (f.error || '') };
    if (f.cancelled) r.cancelled = true;
    if (f.path && !r.name) r.name = String(f.path).replace(/^.*[\\/]/, '');
    const sig = JSON.stringify(r), now = Date.now();
    if (sig === lastFile && now - lastFileT < 400) return;
    lastFile = sig; lastFileT = now;
    emit('file', r);
  }
  window.__hbFileLoaded = fileResult;
  window.__hbAssetResult = fileResult;
  window.__hbTelemetry = function (t) {
    t = parse(t);
    if (!t) return;
    if (!t.__mock) HB.mock.hostTelemetrySeen = true;
    emit('telemetry', t);
  };

  /* ------------------------------------------------------------------ */
  /* Mock engine: telemetry only — the UI itself owns board state when   */
  /* no host is attached.                                                 */
  /* ------------------------------------------------------------------ */
  const STRINGS = [
    { n: 'E', hz: 82.41 }, { n: 'A', hz: 110.0 }, { n: 'D', hz: 146.83 },
    { n: 'G', hz: 196.0 }, { n: 'B', hz: 246.94 }, { n: 'E', hz: 329.63 },
  ];

  HB.mock = {
    hostTelemetrySeen: false,
    timer: 0,
    onMessage: function () { /* standalone: UI state is authoritative */ },
    start: function (getBoard) {
      if (HB.bridge.native || this.timer) return;
      let t = 0, lastPluck = -10, str = STRINGS[1], drift = 0, seed = 7;
      const rnd = function () { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
      const step = 1 / 30;
      this.timer = setInterval(function () {
        if (HB.mock.hostTelemetrySeen) return;
        t += step;
        if (t - lastPluck > 1.25) {
          lastPluck = t;
          str = STRINGS[Math.floor(rnd() * STRINGS.length)];
          drift = (rnd() - 0.5) * 18;
        }
        const age = t - lastPluck;
        const env = Math.exp(-age * 2.1);
        const inPk = 0.5 * env * (0.92 + 0.08 * rnd()) + 0.002;
        const b = getBoard();
        let gain = 1, cpu = 0, active = 0;
        const anySolo = b.order.some(function (id) { return b.slots[id].solo; });
        const slotTel = [];
        for (let i = 0; i < 12; i++) slotTel.push({ level: 0, active: 0 });
        b.order.forEach(function (id) {
          const s = b.slots[id];
          const m = HB.PEDAL_BY_ID[s.model];
          const osMul = [1, 1, 2.1, 4.3][s.deep.os | 0] || 1;
          cpu += 0.35 * osMul;
          if (b.bypassAll || s.bypass || (anySolo && !s.solo)) return;
          active++;
          if (m.cat === 'drive' || m.cat === 'amp') gain *= 1 + s.k[0] * 3;
          if (m.cat === 'dyn') gain *= 0.8 + s.k[0] * 0.6;
          if (id >= 0 && id < 12) slotTel[id] = { level: Math.min(1.4, Math.tanh(inPk * gain * 1.6) / 1.1), active: 1 };
        });
        const sat = Math.tanh(inPk * gain * 1.6) / 1.1;
        const outPk = (b.bypassAll ? inPk : sat * (0.4 + b.level)) * (b.mix * 0.15 + 0.85);
        const cents = drift * Math.exp(-age * 1.4) + Math.sin(t * 5) * 1.5;
        window.__hbTelemetry({
          __mock: true,
          in: [inPk, inPk * 0.97],
          out: [Math.min(1.4, outPk), Math.min(1.4, outPk * 0.98)],
          tuner: env > 0.05 ? { hz: str.hz * Math.pow(2, cents / 1200), note: str.n, cents: cents } : null,
          latencyMs: b.quality === 'live' ? 0 : null,
          cpu: cpu,
          active: active,
          slots: slotTel,
        });
      }, 1000 * step);
    },
  };
})();
