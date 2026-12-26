/* Hypnomix · client for Ardour's MCP HTTP surface (libs/surfaces/mcp_http).
   JSON-RPC 2.0 over HTTP POST to /mcp. Tool names are the underscore aliases from tools_json.inc
   (tracks_list, transport_play, track_set_fader_db, ...); the server canonicalises them to slash form.

   The surface sends no CORS headers, so a page opened from file:// cannot read its replies. The HypnoMix app
   serves this page at /daw/ and forwards POST /mcp to the engine it runs (hypnomix/app/daw.py), on the same
   origin, with the page's token (window.HX_TOKEN). Opened from file://, it can only show the mock session. */
(function () {
  'use strict';
  const HX = window.HX;

  const DIRECT = 'http://127.0.0.1:4820/mcp';
  const viaProxy = location.protocol.startsWith('http') && location.port !== '4820';
  const token = window.HX_TOKEN && !/^__/.test(window.HX_TOKEN) ? window.HX_TOKEN : '';
  const clientVersion = window.HX_VERSION && !/^__/.test(window.HX_VERSION) ? window.HX_VERSION : 'unknown';   // the app's own, put in the page by the server

  /* tools that only look: everything else is taken as a change (the page shows "unsaved" at once; the app's own count decides).
     Launching or stopping a clip or a scene plays, like the transport: it changes nothing that is saved. */
  const READS = /(_get_|_get$|_list|_status|_describe)|^(transport_|meters_|session_(get|save|export|list|quick_snapshot)|export_|plugin_editor_(state|open|close)$)|^(cue_launch|cue_stop|scene_launch|device_watch|device_unwatch|device_response|scene\/list|track_freeze_state|plugin_inline_display|midi_note_preview)$/;

  /* tools the app's proxy (hypnomix/app/daw.py RPC_TIMEOUT / SLOW_TOOLS) waits 8 s, 35 s, or 45 s on: the page waits a
     little longer than the proxy, so a 5 s stop wait on play/launch/arm or a bounce is never aborted early in JS */
  const SLOW_MS = {
    transport_play: 9000, transport_loop_toggle: 9000, transport_stop: 9000,
    cue_launch: 9000, cue_stop: 9000, scene_launch: 9000,
    track_set_rec_enable: 9000, transport_set_record_enable: 9000,
    cue_record_arm: 9000, cue_record_stop: 40000,
    plugin_editor_open: 20000, plugin_editor_close: 9000,
    track_remove: 40000, plugin_remove: 40000, comp_range: 40000,
    group_create: 40000, group_add: 40000, group_remove: 40000, group_delete: 40000,
    session_export_mix: 50000, stems_export: 50000, track_bounce: 50000, track_freeze: 50000,
  };
  /* a change with no entry above: the proxy still waits 8 s on it (RPC_TIMEOUT). With the page's 4 s the page gave up
     first on a slow machine: it said "timed out", put the value back and dropped the undo step, and the engine then
     made the change anyway. A read keeps the short wait (the poll loop must notice a lost engine quickly). */
  const WRITE_MS = 9000;
  const waitFor = (name) => (READS.test(name) ? 0 : Math.max(WRITE_MS, mcp.timeoutMs));
  /* a rename went through: the name at the top shows it at once, not only after the session is opened again */
  function renamed(args) {
    const n = args && typeof args.newName === 'string' ? args.newName.trim() : '';
    if (!n || !HX.S || !HX.S.session) return;
    HX.S.session.name = n;
    const el = typeof document !== 'undefined' && document.getElementById ? document.getElementById('sessionName') : null;
    if (el) el.textContent = n;
  }

  /* The page keeps a note's chance as 0-100 (%); the engine's midi_note_edit takes 0.0-1.0 (it refuses 1-100 as
     "Invalid probability"). Converted here, at the one door every engine call goes through (call and callBatch). */
  const pctToFrac = (it) => (it && typeof it.probability === 'number' && isFinite(it.probability)
    ? Object.assign({}, it, { probability: Math.max(0, Math.min(1, it.probability / 100)) }) : it);
  function toEngineArgs(name, a) {
    if (name !== 'midi_note_edit' || !a) return a;
    const out = Object.assign({}, a);
    if (Array.isArray(out.edits)) out.edits = out.edits.map(pctToFrac);
    if (Array.isArray(out.add)) out.add = out.add.map(pctToFrac);
    return out;
  }
  HX._toEngineArgs = toEngineArgs;

  /* Values a knob or a fader sends while it is dragged: [the control, the argument that holds the value]. The engine
     answers each request on a thread of its own, so of two that are out together the older one could be written last:
     the fader showed -3.9 dB and the song kept -3.1. One control has one request out at a time. What comes meanwhile
     waits, and only the newest of it is sent. */
  const VALUES = {
    track_set_fader_db: ['fader', 'db'], track_set_fader_position: ['fader', 'position'], track_set_gain: ['fader', 'db'],
    track_set_pan: ['pan', 'position'], track_set_pan_width: ['width', 'width'],
    track_set_mute: ['mute', 'value'], track_set_solo: ['solo', 'value'],
    track_set_send_level_db: ['send', 'db'], track_set_send_level_position: ['send', 'position'],
    plugin_set_parameter_by_index_value: ['param', 'value'], region_set_gain_db: ['clip', 'db'],
  };
  /* Two tracks taken out at the same moment can bring the engine down: the second waits for the answer to the first,
     whoever asks. */
  let removing = Promise.resolve();
  function oneRemovalAtATime(name, send) {
    if (name !== 'track_remove') return send();
    const mine = removing.then(send);
    removing = mine.catch(() => {});
    return mine;
  }

  const out = new Map();
  function inOrder(name, args, send) {
    const v = VALUES[name];
    if (!v) return send();
    const key = v[0] + ' ' + Object.keys(args).filter((k) => k !== v[1]).sort().map((k) => k + '=' + args[k]).join(' ');
    const cur = out.get(key);
    if (cur) {
      const mine = { structuredContent: Object.assign({}, args) };   /* what a skipped step is answered with: the value it asked for */
      const older = cur.next;
      const next = cur.next = { send };
      return new Promise((ok, no) => {
        next.ok = (r) => { ok(r); if (older) older.skip(); };
        next.no = (e) => { no(e); if (older) older.no(e); };
        next.skip = () => { ok(mine); if (older) older.skip(); };
      });
    }
    const run = (go) => {
      const me = {};
      out.set(key, me);
      const p = go();
      const then = () => { if (me.next) run(me.next.send).then(me.next.ok, me.next.no); else out.delete(key); };
      p.then(then, then);
      return p;
    };
    return run(send);
  }

  const IMPORTING = 'your audio is still being added to the song. Try again in a moment';
  /* After a tempo change the engine goes on working out clip positions (and where an edit lands) with the tempos from
     before, until it is asked for the transport (measured): so it is asked at once. */
  const changesTempo = (name, args, r) => /^tempo_set_(points|meter)$/.test(name)
    || (/^session_(undo|redo)$/.test(name) && (args.count > 1 || /tempo|meter/.test(String((r && (name === 'session_undo' ? r.nextRedo : r.nextUndo)) || ''))));
  const mcp = (HX.mcp = {
    endpoint: viaProxy ? '/mcp' : DIRECT,
    connected: false,
    _starting: false,
    serverInfo: null,
    tools: [],
    _id: 0,
    timeoutMs: 4000,

    async rpc(method, params, isNotification, timeoutMs) {
      const body = { jsonrpc: '2.0', method };
      if (params !== undefined) body.params = params;
      if (mcp._starting && method === 'tools/call') throw new Error('engine is starting; try again');
      if (mcp._importing && method === 'tools/call' && params && params.name !== 'session_import_audio') throw new Error(IMPORTING);   // the engine's one thread is copying files: the app would only answer 503

      if (!isNotification) body.id = ++mcp._id;
      const limit = timeoutMs > 0 ? timeoutMs : mcp.timeoutMs;
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), limit);
      const long = limit > mcp.timeoutMs;       // a change or a slow tool: while one is out, a poll that times out is waiting behind it
      if (long) mcp.busy = (mcp.busy || 0) + 1;
      let res, text;
      try {
        res = await fetch(mcp.endpoint, {
          method: 'POST',
          cache: 'no-store',
          headers: Object.assign({ 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
            token && mcp.endpoint === '/mcp' ? { 'X-Hypnomix': token } : {}),
          body: JSON.stringify(body),
          signal: ctl.signal,
        });
        /* the limit covers the body as well: headers that arrive and a body that never ends used to wait for ever */
        if (!isNotification && res.status !== 403) text = await res.text();
      } catch (e) {
        throw new Error(e.name === 'AbortError' ? 'timed out after ' + limit + ' ms' : 'cannot reach ' + mcp.endpoint + (location.protocol === 'file:' ? ' (from file:// the browser blocks it: open it from HypnoDAW, /daw/)' : ''));
      } finally {
        clearTimeout(timer);
        if (long) mcp.busy = Math.max(0, (mcp.busy || 0) - 1);
      }
      if (isNotification) return null;
      if (res.status === 403) throw new Error('the app refused the call: reload the page from HypnoDAW');
      let msg;
      try { msg = JSON.parse(text); } catch (e) { throw new Error(res.ok ? 'reply is not JSON' : 'HTTP ' + res.status + ' from ' + mcp.endpoint); }
      if (!msg || typeof msg !== 'object') throw new Error(res.ok ? 'reply is not JSON' : 'HTTP ' + res.status + ' from ' + mcp.endpoint);
      if (res.ok) mcp.lastReplyAt = performance.now();   // the engine answered (the poll loop tells "slow" from "gone" by it)
      if (msg.error) {
        const code = msg.error.code;
        const plain = { '-32602': 'Invalid parameters', '-32601': 'Not found', '-32600': 'Invalid request', '-32603': 'Engine error', '-32000': 'Engine busy' }[String(code)];
        const said = typeof msg.error.message === 'string' ? msg.error.message.trim() : '';
        const rawMsg = /^busy importing/.test(said) ? IMPORTING : said;   // the app's own words for the same thing
        const err = new Error(rawMsg || plain || 'Engine request failed');
        err.code = code;
        throw err;
      }
      return msg.result;
    },

    /* a call sent while the page closes: kept alive by the browser, nothing waits for its answer */
    beacon(name, args) {
      try {
        fetch(mcp.endpoint, { method: 'POST', keepalive: true,
          headers: Object.assign({ 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' }, token && mcp.endpoint === '/mcp' ? { 'X-Hypnomix': token } : {}),
          body: JSON.stringify({ jsonrpc: '2.0', id: ++mcp._id, method: 'tools/call', params: { name, arguments: args || {} } }) }).catch(() => {});
      } catch (e) {}
    },

    /* tools/call → the tool's structured JSON (structuredContent, or content[0].text parsed) */
    async call(name, args, opts) {
      const t0 = performance.now();
      const locatingWhilePlaying = (name === 'transport_locate_sample' || name === 'transport_locate') && HX.T && HX.T.playing;
      if (locatingWhilePlaying) HX._locatingUntil = Math.max(HX._locatingUntil || 0, t0 + 800);
      try {
        if (name === 'session_save' && HX.endAuditions) await HX.endAuditions('saving').catch(() => {});   // whoever saves: a tried value (Hear it) is put back first, never written into the file
        if ((name === 'session_save' || name === 'session_save_as' || name === 'session_save_template')
            && HX.timeOps && typeof HX.timeOps.cleanupBeforeSave === 'function') {
          await HX.timeOps.cleanupBeforeSave().catch(() => {});
        }
        let callArgs = args ? Object.assign({}, args) : {};
        if ((name === 'session_export_mix' || name === 'stems_export' || name === 'track_bounce')
            && callArgs.end_samples == null
            && HX.timeOps && typeof HX.timeOps.hasActiveHoldings === 'function' && HX.timeOps.hasActiveHoldings()
            && typeof HX.timeOps.exportEndSamples === 'function') {
          const endS = HX.timeOps.exportEndSamples();
          if (endS > 0) {
            if (callArgs.start_samples == null) callArgs.start_samples = 0;
            callArgs.end_samples = endS;
          }
        }
        const r = await inOrder(name, callArgs, () => oneRemovalAtATime(name, () => mcp.rpc('tools/call', { name, arguments: toEngineArgs(name, callArgs) }, false, (opts && opts.timeoutMs) || SLOW_MS[name] || SLOW_MS[String(name).replace(/\//g, '_')] || waitFor(String(name)))));
        if (!(opts && opts.quiet)) HX.log('mcp', name + ' ' + JSON.stringify(callArgs) + '  · ' + Math.round(performance.now() - t0) + ' ms');
        if (r && r.isError) throw new Error((r.content && r.content[0] && r.content[0].text) || 'tool error');
        if (!READS.test(name) && HX.markDirty) HX.markDirty();   // a change reached the engine: the session has unsaved edits (the app keeps the true count)
        if (name === 'session_rename') renamed(callArgs);
        if (changesTempo(name, callArgs, r && r.structuredContent)) await mcp.rpc('tools/call', { name: 'transport_get_state', arguments: {} }).catch(() => {});
        if (r && r.structuredContent !== undefined) return r.structuredContent;
        const txt = r && r.content && r.content[0] && r.content[0].text;
        try { return JSON.parse(txt); } catch (e) { return txt; }
      } catch (e) {
        /* having to wait for files that are being added is not a fault */
        if (!(opts && opts.quiet)) HX.log(e.message === IMPORTING ? 'mcp' : 'err', name + ' ' + JSON.stringify(args || {}) + '  · ' + e.message + (e.code != null ? ' [' + e.code + ']' : ''));
        if (!READS.test(name) && /^timed out/.test(String(e && e.message)) && HX.markDirty) HX.markDirty();   // the engine may still make the change: the app's own count decides
        throw e;
      } finally {
        if (locatingWhilePlaying) HX._locatingUntil = performance.now() + 250;
      }
    },

    /* Send multiple tools/call updates in a single HTTP round-trip via /mcp JSON-RPC batching (up to 50 per chunk). */
    async callBatch(calls, opts) {
      if (!calls || !calls.length) return [];
      if (!viaProxy || mcp.endpoint !== '/mcp' || calls.length === 1) {
        const out = [];
        for (let i = 0; i < calls.length; i++) out.push(await mcp.call(calls[i].name, calls[i].args, opts));
        return out;
      }
      if (mcp._starting) throw new Error('engine is starting; try again');
      if (mcp._importing) throw new Error(IMPORTING);
      const results = [];
      let anyWrite = false;
      for (let off = 0; off < calls.length; off += 45) {
        const chunk = calls.slice(off, off + 45);
        const batch = chunk.map((c) => {
          if (!READS.test(c.name)) anyWrite = true;
          return { jsonrpc: '2.0', id: ++mcp._id, method: 'tools/call', params: { name: c.name, arguments: toEngineArgs(c.name, c.args || {}) } };
        });
        let chunkLimit = (opts && opts.timeoutMs) || mcp.timeoutMs;
        for (let ci = 0; ci < chunk.length; ci++) {
          const cname = String(chunk[ci].name || '');
          const ms = SLOW_MS[cname] || SLOW_MS[cname.replace(/\//g, '_')] || waitFor(cname);
          if (ms > chunkLimit) chunkLimit = ms;
        }
        /* a batch that fails part-way has still made its earlier changes: the session counts as unsaved */
        const failed = (message, src, maybeApplied) => {
          const err = new Error(message);
          if (src && src.code != null) err.code = src.code;
          if (src && src.data !== undefined) err.data = src.data;
          if (anyWrite && (maybeApplied || off > 0) && HX.markDirty) HX.markDirty();
          return err;
        };
        const ctl = new AbortController();
        const timer = setTimeout(() => ctl.abort(), chunkLimit);
        const t0 = performance.now();
        const long = chunkLimit > mcp.timeoutMs;
        if (long) mcp.busy = (mcp.busy || 0) + 1;
        let res, text;
        try {
          res = await fetch(mcp.endpoint, {
            method: 'POST',
            cache: 'no-store',
            headers: Object.assign({ 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
              token ? { 'X-Hypnomix': token } : {}),
            body: JSON.stringify(batch),
            signal: ctl.signal,
          });
          if (res.status !== 403) text = await res.text();   // the limit covers the body as well
        } catch (e) {
          const late = e.name === 'AbortError';
          throw failed(late ? 'timed out after ' + chunkLimit + ' ms' : 'cannot reach ' + mcp.endpoint, null, late);
        } finally {
          clearTimeout(timer);
          if (long) mcp.busy = Math.max(0, (mcp.busy || 0) - 1);
        }
        if (res.status === 403) throw failed('the app refused the call: reload the page from HypnoDAW');
        let arr;
        try { arr = JSON.parse(text); } catch (e) { throw failed(res.ok ? 'reply is not JSON' : 'HTTP ' + res.status + ' from ' + mcp.endpoint); }
        if (res.ok && arr && typeof arr === 'object') mcp.lastReplyAt = performance.now();
        if (!Array.isArray(arr)) {
          /* the proxy's answer to a batch that stopped part-way: error.data says how many calls were applied */
          if (arr && arr.error) throw failed(arr.error.message || 'Engine request failed', arr.error, !(arr.error.data && arr.error.data.applied === 0));
          arr = [arr];
        }
        if (!(opts && opts.quiet)) HX.log('mcp', 'batch(' + chunk.length + ') · ' + Math.round(performance.now() - t0) + ' ms');
        /* JSON-RPC lets a server answer a batch in any order: each reply goes to its own call by id, and a call with
           no reply is an error (it used to shift every later result one place, onto the wrong call) */
        const byId = new Map();
        for (let i = 0; i < arr.length; i++) if (arr[i] && arr[i].id != null) byId.set(arr[i].id, arr[i]);
        if (byId.size) {
          arr = batch.map((b) => byId.get(b.id));
          if (arr.some((m) => !m)) throw failed('the engine did not answer every call in the batch', null, true);
        }
        for (let i = 0; i < arr.length; i++) {
          const msg = arr[i];
          if (msg && msg.error) throw failed(msg.error.message || 'Engine request failed', msg.error, true);
          const r = msg && msg.result;
          if (r && r.isError) throw failed((r.content && r.content[0] && r.content[0].text) || 'tool error', null, true);
          if (r && r.structuredContent !== undefined) results.push(r.structuredContent);
          else {
            const txt = r && r.content && r.content[0] && r.content[0].text;
            try { results.push(JSON.parse(txt)); } catch (e) { results.push(txt); }
          }
        }
      }
      if (anyWrite && HX.markDirty) HX.markDirty();
      return results;
    },

    async connect() {
      const init = await mcp.rpc('initialize', { protocolVersion: '2025-03-26', capabilities: {}, clientInfo: { name: 'hypnomix-daw-view', version: clientVersion } });
      mcp.serverInfo = init && init.serverInfo;
      await mcp.rpc('notifications/initialized', undefined, true).catch(() => {});
      const list = await mcp.rpc('tools/list', {});
      mcp.tools = (list && list.tools ? list.tools : []).map((t) => t.name);
      mcp.connected = true;
      HX.log('mcp', 'initialize → ' + (mcp.serverInfo && mcp.serverInfo.version ? 'version ' + mcp.serverInfo.version : 'no version') + ', ' + mcp.tools.length + ' tools');
      return init;
    },
    disconnect() { mcp.connected = false; mcp.serverInfo = null; },
    has(name) { return !mcp.tools.length || mcp.tools.includes(name); },

    /* ── typed wrappers for what the UI uses ── */
    sessionInfo: () => mcp.call('session_get_info'),
    tracksList: () => mcp.call('tracks_list', { includeHidden: false }),
    trackInfo: (id) => mcp.call('track_get_info', { id }),
    trackRegions: (id) => mcp.call('track_get_regions', { id }),
    transportState: () => mcp.call('transport_get_state'),
    play: () => mcp.call('transport_play'),
    stop: () => mcp.call('transport_stop'),
    gotoStart: () => mcp.call('transport_goto_start'),
    locate: (sample) => mcp.call('transport_locate_sample', { sample: Math.max(0, Math.round(sample)) }),
    loopToggle: (enabled) => mcp.call('transport_loop_toggle', enabled === undefined ? {} : { enabled }),
    loopRange: (startSample, endSample) => mcp.call('transport_loop_location_samples', { startSample: Math.max(0, Math.round(startSample)), endSample: Math.round(endSample) }),
    /* the schema's argument is `enabled`; the surface reads it with a throwing ptree get, so a wrong name is not a clean error */
    recEnable: (enabled) => mcp.call('transport_set_record_enable', { enabled }),
    setFaderDb: (id, db) => mcp.call('track_set_fader_db', { id, db: HX.clamp(db, -193, 6) }),
    renameTrack: (id, newName) => mcp.call('track_rename', { id, newName }),
    /* Ardour pan: 0.0 = right, 0.5 = centre, 1.0 = left. UI pan: −1 left … +1 right */
    setPan: (id, pan) => mcp.call('track_set_pan', { id, position: HX.clamp((1 - pan) / 2, 0, 1) }),
    setMute: (id, value) => mcp.call('track_set_mute', { id, value }),
    setSolo: (id, value) => mcp.call('track_set_solo', { id, value }),
    setRecEnable: (id, value) => mcp.call('track_set_rec_enable', { id, value }),
    setSendDb: (id, sendIndex, db) => mcp.call('track_set_send_level_db', { id, sendIndex, db: HX.clamp(db, -193, 6) }),
    setSendPosition: (id, sendIndex, postFader) => mcp.call('track_set_send_position', { id, sendIndex, postFader: !!postFader }),
    setPluginEnabled: (id, pluginIndex, enabled) => mcp.call('plugin_set_enabled', { id, pluginIndex, enabled }),
    setRegionGainDb: (regionId, db) => mcp.call('region_set_gain_db', { regionId, db }),
    undo: (count) => mcp.call('session_undo', { count: count || 1 }),
    redo: (count) => mcp.call('session_redo', { count: count || 1 }),
    save: (snapshotName) => mcp.call('session_save', snapshotName ? { snapshotName, switchToSnapshot: false } : {}),
    listSnapshots: () => mcp.call('session_list_snapshots'),
    quickSnapshot: (switchToSnapshot) => mcp.call('session_quick_snapshot', { switchToSnapshot: !!switchToSnapshot }),
  });

  function httpError(r, j) { const e = new Error(j.error || r.statusText); e.status = r.status; e.body = j; return e; }

  /* the hypnomix app around this page (served at /daw/): the engine supervisor and the Assistant */
  HX.api = {
    inApp: !!token,
    /* a refusal throws an Error with .status and .body (the app's JSON): "unsaved" (409) is asked about, not shown */
    timeoutMs: 15000,   /* GET only: a POST has no limit unless the caller passes { timeoutMs } (pick dialogs, scans and exports are long and user-driven) */
    async _fetch(u, init, timeoutMs) {
      if (!(timeoutMs > 0)) return fetch(u, init);
      const limit = timeoutMs;
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), limit);
      try { return await fetch(u, Object.assign({}, init, { signal: ctl.signal })); }
      catch (e) { throw e && e.name === 'AbortError' ? new Error('HypnoDAW did not answer within ' + Math.round(limit / 1000) + ' s') : e; }
      finally { clearTimeout(timer); }
    },
    async get(u, opts) { const r = await HX.api._fetch(u, { cache: 'no-store' }, (opts && opts.timeoutMs) || HX.api.timeoutMs); const j = await r.json().catch(() => ({})); if (!r.ok) throw httpError(r, j); return j; },
    async post(u, body, opts) {
      if (u === '/api/daw/save' && HX.timeOps && typeof HX.timeOps.cleanupBeforeSave === 'function') {
        await HX.timeOps.cleanupBeforeSave().catch(() => {});
      }
      const r = await HX.api._fetch(u, { method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json', 'X-Hypnomix': token }, body: JSON.stringify(body || {}) }, opts && opts.timeoutMs);
      const j = await r.json().catch(() => ({})); if (!r.ok) throw httpError(r, j); return j;
    },
  };

  /* the engine's plug-in index for a devOn/devParam op (differs from list position when the engine hides processors) */
  function opPluginIndex(op) {
    if (typeof op.pluginIndex === 'number') return op.pluginIndex;
    const pos = op.param === 'devOn' ? op.key : op.key[0];
    const t = HX.track && HX.track(op.trackId);
    const d = t && t.devices && t.devices[pos];
    return d && typeof d.index === 'number' ? d.index : pos;
  }

  /* what the UI would call, as text, for change cards and the log (mock or real) */
  HX.describeOp = function (op) {
    switch (op.param) {
      case 'fader': return { tool: 'track_set_fader_db', args: { id: op.trackId, db: +op.after.toFixed(2) } };
      case 'pan': return { tool: 'track_set_pan', args: { id: op.trackId, position: +((1 - op.after) / 2).toFixed(3) } };
      case 'mute': return { tool: 'track_set_mute', args: { id: op.trackId, value: op.after } };
      case 'name': return { tool: 'track_rename', args: { id: op.trackId, newName: op.after } };
      case 'solo': return { tool: 'track_set_solo', args: { id: op.trackId, value: op.after } };
      case 'send': return { tool: 'track_set_send_level_db', args: { id: op.trackId, sendIndex: op.key, db: +op.after.toFixed(2) } };
      case 'sendPos': return { tool: 'track_set_send_position', args: { id: op.trackId, sendIndex: op.key, postFader: !!op.after } };
      case 'frozen': return { tool: op.after ? 'track_freeze' : 'track_unfreeze', args: { track_id: op.trackId } };
      case 'crossfadeAssign': return { tool: '(local)', args: { id: op.trackId, assign: op.after || null } };
      case 'crossfader': return { tool: '(local)', args: { value: +Number(op.after || 0).toFixed(3) } };
      case 'devOn': return { tool: 'plugin_set_enabled', args: { id: op.trackId, pluginIndex: opPluginIndex(op), enabled: op.after } };
      case 'devParam': return { tool: 'plugin_set_parameter_by_index_value', args: { id: op.trackId, pluginIndex: opPluginIndex(op), parameterIndex: op.realIndex != null ? op.realIndex : op.key[1], value: op.after } };
      case 'clipGain': return { tool: 'region_set_gain_db', args: { regionId: op.key, db: +op.after.toFixed(2) } };
      case 'clipStart': return { tool: 'region_move_to_sample', args: { regionId: op.key, sample: Math.round(HX.beatsToSec(op.after) * HX.S.session.sampleRate) } };
      default: return (HX.describeRegionOp && HX.describeRegionOp(op)) || { tool: '(local)', args: {} };
    }
  };

  /* Reversible MCP mix batch (DAWZY / ai-daw pattern): runs an ordered list of
     { label, tool, args, undoTool, undoArgs } mutations, returning a structured diff and
     a one-call rollback() function. If any step throws, already-applied steps roll back
     in reverse order before rethrowing. */
  mcp.runReversibleBatch = async function (steps, opts) {
    const list = Array.isArray(steps) ? steps : [];
    const callFn = (opts && typeof opts.call === 'function') ? opts.call : mcp.call.bind(mcp);
    const applied = [];

    async function rollbackApplied() {
      const errors = [];
      const todo = applied.splice(0);   // taken out first: a second rollback() (a double click on Undo all) must not undo twice
      for (let i = todo.length - 1; i >= 0; i--) {
        const entry = todo[i];
        if (!entry.undoTool) continue;
        try {
          await callFn(entry.undoTool, entry.undoArgs || {});
        } catch (err) {
          errors.push({ step: entry.label || entry.undoTool, error: err && err.message ? err.message : String(err) });
        }
      }
      return { ok: errors.length === 0, rolledBack: todo.length, errors };
    }

    for (let i = 0; i < list.length; i++) {
      const s = list[i] || {};
      if (!s.tool) throw new Error('runReversibleBatch step ' + i + ' missing tool');
      try {
        const result = await callFn(s.tool, s.args || {});
        applied.push({
          label: s.label || s.tool,
          tool: s.tool,
          args: s.args || {},
          undoTool: s.undoTool || null,
          undoArgs: s.undoArgs || null,
          result,
        });
      } catch (err) {
        const rb = await rollbackApplied();
        const wrapped = new Error('Reversible MCP batch failed at step ' + i + ' (' + (s.label || s.tool) + '): ' + (err && err.message ? err.message : String(err)));
        wrapped.rollback = rb;
        wrapped.cause = err;
        throw wrapped;
      }
    }

    return {
      ok: true,
      count: applied.length,
      diff: applied.map((a) => ({ label: a.label, tool: a.tool, args: a.args, undoTool: a.undoTool, undoArgs: a.undoArgs })),
      rollback: rollbackApplied,
    };
  };
})();
