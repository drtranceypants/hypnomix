/* HypnoMix AI Assistant Voice Mode (served at /voice.js).
 * Zero idle overhead: creates no audio/speech handles until the user clicks the mic or presses the PTT hotkey.
 * Tier 1: Native macOS Speech framework bridge (Hypnomix.app WKWebView -> webkit.messageHandlers.hxVoice).
 * Tier 2: Browser Web Speech API (SpeechRecognition / webkitSpeechRecognition on Chrome, Edge, Safari, Windows).
 * Supports push-to-talk (hold-to-talk + tap-to-toggle), auto-send vs review-before-send, hands-free A/B commands,
 * separate voice mic choice from DAW record input, automatic disable while a track is record-armed & recording,
 * playback ducking/restore while listening, and optional Read Replies Aloud with barge-in.
 * Safety: Voice Mode NEVER auto-applies mutating changes; speaking "approve" only highlights the Approve button.
 */
(function () {
  'use strict';
  const SPEAK_KEY = 'hx.assistant.speak';
  const AUTOSEND_KEY = 'hx.voice.autoSend';
  const MIC_ID_KEY = 'hx.voice.micId';
  const MIC_LBL_KEY = 'hx.voice.micLabel';
  const DUCK_KEY = 'hx.voice.duck';
  const PTT_MODE_KEY = 'hx.voice.pttMode';
  const DUCK_DB = -12;
  const HOLD_THRESHOLD_MS = 220;

  function getSpeechCtor() {
    return (typeof window !== 'undefined')
      ? (window.SpeechRecognition || window.webkitSpeechRecognition || null)
      : null;
  }

  let listening = false;
  let activeBackend = null;
  let recog = null;
  let activeCb = null;
  let latestText = '';
  let deliveredFinal = false;
  let sessionSeq = 0;
  let activeSessionId = 0;
  let errored = false;      // this session reported an error: never auto-send its partial text
  let confirmed = false;    // the microphone is really live (permission prompts are behind us)
  let stopTimer = null;
  let blurTimer = null;
  let lastUtterance = null; // Safari drops an utterance that is garbage-collected mid-speech
  let duckState = { active: false, restores: [] };

  function lsGet(k) {
    try { return typeof localStorage !== 'undefined' ? localStorage.getItem(k) : null; }
    catch (_) { return null; }
  }
  function lsSet(k, v) {
    try { if (typeof localStorage !== 'undefined') localStorage.setItem(k, String(v)); }
    catch (_) {}
  }

  function later(fn, ms) {
    return typeof setTimeout === 'function' ? setTimeout(fn, ms) : null;
  }
  function cancelTimer(t) {
    if (t != null && typeof clearTimeout === 'function') clearTimeout(t);
    return null;
  }

  function isMacPlatform() {
    try {
      return typeof navigator !== 'undefined' && /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent || '');
    } catch (_) {
      return false;
    }
  }

  function getHotkeyLabel() {
    return isMacPlatform() ? '⌥⇧V' : 'Alt+Shift+V';
  }

  function hasNativeBridge() {
    try {
      return !!(typeof window !== 'undefined'
        && window.webkit
        && window.webkit.messageHandlers
        && window.webkit.messageHandlers.hxVoice
        && typeof window.webkit.messageHandlers.hxVoice.postMessage === 'function');
    } catch (_) {
      return false;
    }
  }

  function hasWebSpeech() {
    return typeof getSpeechCtor() === 'function';
  }

  function hasTts() {
    try {
      return !!(typeof window !== 'undefined' && window.speechSynthesis && typeof window.SpeechSynthesisUtterance === 'function');
    } catch (_) {
      return false;
    }
  }

  function supported() {
    if (hasNativeBridge()) return { ok: true, backend: 'native-mac', tts: hasTts(), onDevice: true };
    if (hasWebSpeech()) return { ok: true, backend: 'web-speech', tts: hasTts(), onDevice: false };
    return { ok: false, backend: 'none', tts: hasTts(), onDevice: false };
  }

  function privacyNotice() {
    const cap = supported();
    if (cap.backend === 'native-mac') {
      return 'Uses macOS on-device Speech Recognition where available. No voice audio is stored.';
    }
    if (cap.backend === 'web-speech') {
      return 'Uses your browser or OS speech service (audio may go to that speech service for transcription). No voice audio is stored by HypnoMix.';
    }
    return 'Voice input is unavailable in this host. Open the HypnoMix app, Chrome, Edge, or Safari to talk to the Assistant.';
  }

  /* ── Settings (auto-send, separate voice mic, ducking, PTT mode, reply-aloud) ── */
  function isSpeakEnabled() {
    return lsGet(SPEAK_KEY) === '1';
  }

  function setSpeakEnabled(on) {
    const val = !!on;
    lsSet(SPEAK_KEY, val ? '1' : '0');
    if (!val) stopSpeaking();
    return val;
  }

  function isAutoSend() {
    const raw = lsGet(AUTOSEND_KEY);
    return raw == null ? true : raw === '1';
  }

  function setAutoSend(on) {
    const val = !!on;
    lsSet(AUTOSEND_KEY, val ? '1' : '0');
    return val;
  }

  function getVoiceMicId() {
    return lsGet(MIC_ID_KEY) || '';
  }

  function getVoiceMicLabel() {
    return lsGet(MIC_LBL_KEY) || 'System default mic';
  }

  function setVoiceMic(deviceId, label) {
    const id = String(deviceId || '').trim();
    lsSet(MIC_ID_KEY, id);
    lsSet(MIC_LBL_KEY, id ? (String(label || '').trim() || id) : 'System default mic');
    return { deviceId: id, label: getVoiceMicLabel() };
  }

  async function listMics() {
    try {
      if (typeof navigator === 'undefined' || !navigator.mediaDevices || typeof navigator.mediaDevices.enumerateDevices !== 'function') {
        return [{ deviceId: '', label: 'System default mic' }];
      }
      const devs = await navigator.mediaDevices.enumerateDevices();
      const inputs = (Array.isArray(devs) ? devs : [])
        .filter((d) => d && d.kind === 'audioinput')
        .map((d, i) => ({ deviceId: String(d.deviceId || ''), label: String(d.label || ('Microphone ' + (i + 1))) }));
      const out = [{ deviceId: '', label: 'System default mic' }];
      inputs.forEach((m) => {
        if (m.deviceId && m.deviceId !== 'default' && !out.some((x) => x.deviceId === m.deviceId)) out.push(m);
      });
      return out;
    } catch (_) {
      return [{ deviceId: '', label: 'System default mic' }];
    }
  }

  function isDuckEnabled() {
    const raw = lsGet(DUCK_KEY);
    return raw == null ? true : raw === '1';
  }

  function setDuckEnabled(on) {
    const val = !!on;
    lsSet(DUCK_KEY, val ? '1' : '0');
    if (!val) restorePlayback();
    return val;
  }

  function getPttMode() {
    const m = lsGet(PTT_MODE_KEY);
    return (m === 'toggle' || m === 'hold') ? m : 'hold';
  }

  function setPttMode(mode) {
    const next = mode === 'toggle' ? 'toggle' : 'hold';
    lsSet(PTT_MODE_KEY, next);
    return next;
  }

  /* ── Record-arm + recording guard (never bleed voice into a take or fight the interface) ── */
  function isBlockedByRecording(ctx) {
    if (ctx && typeof ctx.isRecording === 'function') {
      try { if (ctx.isRecording()) return true; } catch (_) {}
    }
    try {
      const HX = typeof window !== 'undefined' ? window.HX : null;
      if (!HX) return false;
      const recOn = !!(HX.T && HX.T.rec);
      const tracks = (HX.S && HX.S.session && Array.isArray(HX.S.session.tracks)) ? HX.S.session.tracks : [];
      const anyArmed = tracks.some((t) => t && t.arm);
      if (recOn && (anyArmed || !!(HX.T && HX.T.playing))) return true;
      return false;
    } catch (_) {
      return false;
    }
  }

  function recordBlockedMessage() {
    return 'Voice input is paused while a track is record-armed and recording so your voice never bleeds into a take.';
  }

  /* ── Playback ducking while PTT / voice listening is active ── */
  function isPlaybackRunning() {
    try {
      const HX = typeof window !== 'undefined' ? window.HX : null;
      if (HX && HX.T && HX.T.playing) return true;
      if (typeof document !== 'undefined' && document.querySelectorAll) {
        const els = document.querySelectorAll('audio');
        for (let i = 0; i < els.length; i++) {
          if (els[i] && !els[i].paused && !els[i].ended) return true;
        }
      }
    } catch (_) {}
    return false;
  }

  function duckPlayback(opts) {
    if (duckState.active) return true;
    if (!isDuckEnabled()) return false;
    if (opts && opts.duck === false) return false;
    // Native macOS Speech bridge can handle voice processing / AEC itself unless explicitly asked to duck
    if (activeBackend === 'native-mac' && !(opts && opts.forceDuck)) return false;

    const restores = [];
    if (opts && typeof opts.onDuck === 'function') {
      try {
        const r = opts.onDuck(DUCK_DB);
        if (typeof r === 'function') restores.push(r);
      } catch (_) {}
    } else if (typeof window !== 'undefined' && window.HX && typeof window.HX.voiceDuck === 'function') {
      try {
        window.HX.voiceDuck(true, DUCK_DB);
        restores.push(() => { try { window.HX.voiceDuck(false, 0); } catch (_) {} });
      } catch (_) {}
    } else if (typeof window !== 'undefined' && window.HX && window.HX.S && window.HX.S.session && window.HX.S.session.master) {
      const master = window.HX.S.session.master;
      if (typeof master.faderDb === 'number' && Number.isFinite(master.faderDb)) {
        const origDb = master.faderDb;
        const duckedDb = Math.max(-60, origDb + DUCK_DB);
        master.faderDb = duckedDb;
        if (typeof window.HX.emit === 'function') window.HX.emit('voice-duck', { ducked: true, faderDb: duckedDb, origDb });
        restores.push(() => {
          master.faderDb = origDb;
          if (typeof window.HX.emit === 'function') window.HX.emit('voice-duck', { ducked: false, faderDb: origDb, origDb });
        });
      }
    }

    try {
      if (typeof document !== 'undefined' && document.querySelectorAll) {
        const auds = Array.from(document.querySelectorAll('audio'));
        auds.forEach((a) => {
          if (a && typeof a.volume === 'number') {
            const origVol = a.volume;
            a.volume = Math.max(0.05, Math.min(1, origVol * 0.25));
            restores.push(() => { try { a.volume = origVol; } catch (_) {} });
          }
        });
      }
    } catch (_) {}

    if (restores.length) {
      duckState = { active: true, restores };
      return true;
    }
    return false;
  }

  function restorePlayback() {
    if (!duckState.active) return false;
    const fns = duckState.restores.slice();
    duckState = { active: false, restores: [] };
    for (let i = fns.length - 1; i >= 0; i--) {
      try { fns[i](); } catch (_) {}
    }
    return true;
  }

  /* ── Hands-free voice command parser (guided / A/B flow) ──
   * Safety: "approve" NEVER auto-applies. It returns { cmd: 'approve_highlight', autoApply: false }
   * so the UI highlights and focuses the Approve button and waits for a real click or keypress. */
  function parseCommand(raw) {
    const s = String(raw || '').toLowerCase().replace(/[.!?,;:]+$/g, '').replace(/\s+/g, ' ').trim();
    if (!s) return null;
    if (/^(play\s+a|hear\s+a|switch\s+to\s+a|side\s+a|compare\s+a)$/.test(s)) {
      return { cmd: 'play_a', label: 'Play A' };
    }
    if (/^(play\s+b|hear\s+b|switch\s+to\s+b|side\s+b|compare\s+b)$/.test(s)) {
      return { cmd: 'play_b', label: 'Play B' };
    }
    if (/^(stop|stop\s+playback|stop\s+playing|pause|pause\s+playback)$/.test(s)) {
      return { cmd: 'stop_playback', label: 'Stop' };
    }
    if (/^(next|next\s+fix|next\s+card|go\s+next|move\s+on)$/.test(s)) {
      return { cmd: 'next', label: 'Next' };
    }
    if (/^(skip|skip\s+this|skip\s+it|skip\s+fix|pass)$/.test(s)) {
      return { cmd: 'skip', label: 'Skip' };
    }
    if (/^(louder|a\s+bit\s+louder|turn\s+it\s+up|turn\s+up|more\s+volume)$/.test(s)) {
      return { cmd: 'louder', label: 'Louder', deltaDb: 2 };
    }
    if (/^(softer|quieter|a\s+bit\s+softer|a\s+bit\s+quieter|turn\s+it\s+down|turn\s+down|less\s+volume)$/.test(s)) {
      return { cmd: 'softer', label: 'Softer', deltaDb: -2 };
    }
    if (/^(approve|approve\s+this|approve\s+it|yes\s+approve|apply|apply\s+this|apply\s+it|accept\s+this)$/.test(s)) {
      return { cmd: 'approve_highlight', label: 'Approve (click or press Enter to apply)', autoApply: false };
    }
    return null;
  }

  function stripForSpeech(raw) {
    let s = String(raw == null ? '' : raw);
    s = s.replace(/```[\s\S]*?```/g, ' ');
    s = s.replace(/<[^>]+>/g, ' ');
    s = s.replace(/`([^`\n]+)`/g, '$1');
    s = s.replace(/\*\*([^*\n]+)\*\*/g, '$1');
    s = s.replace(/\*([^*\n]+)\*/g, '$1');
    s = s.replace(/https?:\/\/\S+/g, 'link');
    s = s.replace(/^\s*#{1,6}\s+/gm, '');
    s = s.replace(/^\s*[-*•]\s+/gm, '');
    s = s.replace(/\s+/g, ' ').trim();
    if (s.length > 600) {
      const cut = s.slice(0, 600);
      const p = Math.max(cut.lastIndexOf('. '), cut.lastIndexOf('! '), cut.lastIndexOf('? '));
      s = p > 180 ? cut.slice(0, p + 1) : (cut.trim() + '…');
    }
    return s;
  }

  function stopSpeaking() {
    if (!hasTts()) return;
    try { window.speechSynthesis.cancel(); } catch (_) {}
  }

  function speak(text, opts) {
    if (!hasTts()) return false;
    if (!(opts && opts.force) && !isSpeakEnabled()) return false;
    const clean = stripForSpeech(text);
    if (!clean) return false;
    if (opts && opts.waitForPause && isPlaybackRunning()) return false;
    try {
      const synth = window.speechSynthesis;
      synth.cancel();
      // Safari leaves the synthesizer paused after the page was hidden, and then speaks nothing.
      if (synth.paused && typeof synth.resume === 'function') synth.resume();
      const u = new window.SpeechSynthesisUtterance(clean);
      u.rate = 1.04;
      u.pitch = 1.0;
      if (isPlaybackRunning() && !(opts && opts.fullVolume)) {
        u.volume = 0.45; // lower level while music/A/B is playing so it doesn't overpower the audio
      }
      u.onend = u.onerror = () => { if (lastUtterance === u) lastUtterance = null; };
      lastUtterance = u;
      synth.speak(u);
      return true;
    } catch (_) {
      lastUtterance = null;
      return false;
    }
  }

  function explainError(code, fallback) {
    const c = String(code || '').toLowerCase();
    if (c === 'not-allowed') {
      return 'Microphone or speech permission was blocked. Allow microphone access in System Settings or browser permissions and try again.';
    }
    if (c === 'service-not-allowed') {
      return 'Speech recognition is turned off or blocked on this computer. On a Mac, turn on Dictation in System Settings (System Preferences on older macOS), allow the microphone for this page, and try again.';
    }
    if (c === 'language-not-supported') {
      return 'Speech recognition is not available for this language. Switch the browser or system language and try again.';
    }
    if (c === 'interrupted') {
      return 'Voice input was interrupted because another app took the microphone. Click the mic to try again.';
    }
    if (c === 'audio-capture') {
      return 'No microphone was found. Connect or choose an input device and try again.';
    }
    if (c === 'no-speech') {
      return 'Did not hear speech — click the mic and try again.';
    }
    if (c === 'network') {
      return 'Speech recognition could not connect right now. Check your connection or try again.';
    }
    if (c === 'aborted') return '';
    return fallback || ('Voice input error: ' + (code || 'unknown'));
  }

  function finishSession(deliverPartial) {
    const cb = activeCb;
    const text = latestText.trim();
    const shouldDeliver = deliverPartial && !deliveredFinal && !errored && !!text;
    stopTimer = cancelTimer(stopTimer);
    blurTimer = cancelTimer(blurTimer);
    listening = false;
    activeBackend = null;
    recog = null;
    activeCb = null;
    activeSessionId = 0;
    latestText = '';
    deliveredFinal = false;
    errored = false;
    confirmed = false;
    restorePlayback();
    if (shouldDeliver && cb && typeof cb.onFinal === 'function') {
      try { cb.onFinal(text); } catch (_) {}
    }
    if (cb && typeof cb.onEnd === 'function') {
      try { cb.onEnd(); } catch (_) {}
    }
  }

  function start(cb) {
    if (listening) {
      stop();
      return false;
    }
    if (isBlockedByRecording(cb)) {
      const msg = recordBlockedMessage();
      if (cb && typeof cb.onError === 'function') cb.onError(msg);
      return false;
    }
    stopSpeaking();
    const cap = supported();
    if (!cap.ok) {
      const msg = 'Voice input is not supported in this browser. Use the HypnoMix Mac app, Chrome, Edge, or Safari for Voice Mode.';
      if (cb && typeof cb.onError === 'function') cb.onError(msg);
      return false;
    }
    activeCb = cb || {};
    latestText = '';
    deliveredFinal = false;
    errored = false;
    confirmed = false;
    const sid = ++sessionSeq;
    activeSessionId = sid;

    if (cap.backend === 'native-mac') {
      listening = true;
      activeBackend = 'native-mac';
      if (activeCb.duck || activeCb.forceDuck) duckPlayback(activeCb);
      try {
        const msg = {
          op: 'start',
          sessionId: sid,
          lang: (typeof navigator !== 'undefined' && navigator.language) ? navigator.language : 'en-US',
        };
        const micId = getVoiceMicId();
        if (micId) msg.deviceId = micId;
        window.webkit.messageHandlers.hxVoice.postMessage(msg);
        if (activeCb.onStart) activeCb.onStart('native-mac');
        return true;
      } catch (err) {
        listening = false;
        activeBackend = null;
        activeSessionId = 0;
        restorePlayback();
        const errMsg = (err && err.message) ? err.message : 'Could not start macOS Speech Recognition.';
        if (activeCb.onError) activeCb.onError(errMsg);
        activeCb = null;
        return false;
      }
    }

    let r = null;
    try {
      const SpeechCtor = getSpeechCtor();
      r = new SpeechCtor();
      r.continuous = false;
      r.interimResults = true;
      r.maxAlternatives = 1;
      r.lang = (typeof navigator !== 'undefined' && navigator.language) ? navigator.language : 'en-US';
      recog = r;
      listening = true;
      activeBackend = 'web-speech';
      duckPlayback(activeCb);

      // Every handler checks it still belongs to the live session: Safari delivers a late
      // "end" for a recognizer that was already aborted, which used to end the next session.
      r.onstart = () => {
        if (recog !== r) return;
        confirmed = true;
        if (activeCb && activeCb.onStart) activeCb.onStart('web-speech');
      };
      r.onresult = (ev) => {
        if (recog !== r || deliveredFinal) return;   // Safari can repeat the final result
        const results = (ev && ev.results) || [];
        let finalStr = '';
        let interimStr = '';
        for (let i = 0; i < results.length; i++) {
          const res = results[i];
          const alt = res && res[0] ? String(res[0].transcript || '') : '';
          if (res && res.isFinal) finalStr += alt;
          else interimStr += alt;
        }
        confirmed = true;
        const combined = (finalStr + interimStr).trim();
        if (combined) latestText = combined;
        if (finalStr.trim()) {
          deliveredFinal = true;
          const out = finalStr.trim();
          if (activeCb && activeCb.onFinal) activeCb.onFinal(out);
        } else if (combined && activeCb && activeCb.onPartial) {
          activeCb.onPartial(combined);
        }
      };
      r.onerror = (ev) => {
        if (recog !== r) return;
        errored = true;
        restorePlayback();
        const msg = explainError(ev && ev.error, ev && ev.message);
        if (msg && activeCb && activeCb.onError) activeCb.onError(msg);
        // Safari 15 does not always follow an error with "end"; close the session ourselves.
        armStopWatchdog(r, 1200);
      };
      r.onend = () => {
        if (recog !== r) return;
        finishSession(true);
      };
      r.start();
      return true;
    } catch (err) {
      detach(r);
      listening = false;
      activeBackend = null;
      recog = null;
      activeSessionId = 0;
      restorePlayback();
      const msg = (err && err.message) ? err.message : 'Could not start speech recognition.';
      if (activeCb && activeCb.onError) activeCb.onError(msg);
      activeCb = null;
      return false;
    }
  }

  function detach(r) {
    if (!r) return;
    try { r.onstart = r.onresult = r.onerror = r.onend = null; } catch (_) {}
  }

  // A recognizer that was asked to stop but never reports "end" would leave the mic button
  // stuck on "listening" for good. Close the session after a short wait.
  function armStopWatchdog(r, ms) {
    stopTimer = cancelTimer(stopTimer);
    stopTimer = later(() => {
      stopTimer = null;
      if (recog !== r) return;
      detach(r);
      try { if (typeof r.abort === 'function') r.abort(); } catch (_) {}
      finishSession(true);
    }, ms);
  }

  function stop(abortOnly) {
    if (!listening) {
      restorePlayback();
      return;
    }
    if (activeBackend === 'native-mac') {
      const sid = activeSessionId;
      try {
        window.webkit.messageHandlers.hxVoice.postMessage({ op: abortOnly ? 'abort' : 'stop', sessionId: sid });
      } catch (_) {}
      finishSession(!abortOnly);
      return;
    }
    const r = recog;
    if (abortOnly) {
      // Drop the handlers first so the old recognizer's late events cannot touch a new session.
      detach(r);
      try {
        if (r && typeof r.abort === 'function') r.abort();
        else if (r && typeof r.stop === 'function') r.stop();
      } catch (_) {}
      finishSession(false);
      return;
    }
    let asked = false;
    try {
      if (r && typeof r.stop === 'function') { r.stop(); asked = true; }
    } catch (_) {}
    if (!listening || recog !== r) return;       // "end" already arrived
    if (!asked) { detach(r); finishSession(true); return; }
    armStopWatchdog(r, 2000);
  }

  function stopIfRecording(ctx) {
    if (listening && isBlockedByRecording(ctx)) {
      stop(true);
      return true;
    }
    return false;
  }

  /* ── Push-to-Talk Hotkey Controller (hold-to-talk + tap-to-toggle, works while unfocused) ── */
  function isHotkeyEvent(e) {
    return !!(e && e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey
      && (e.code === 'KeyV' || String(e.key || '').toLowerCase() === 'v'));
  }

  function createPttController(opts) {
    const o = opts || {};
    let downAt = 0;
    let pttHeld = false;
    const threshold = Number(o.holdMs) > 0 ? Number(o.holdMs) : HOLD_THRESHOLD_MS;

    function onKeyDown(e) {
      if (!isHotkeyEvent(e)) return false;
      if (e.repeat) { if (e.preventDefault) e.preventDefault(); return true; }
      if (e.preventDefault) e.preventDefault();
      if (listening) {
        // Second tap in toggle mode stops & sends once
        pttHeld = false;
        downAt = 0;
        if (typeof o.onStop === 'function') o.onStop();
        else stop(false);
        return true;
      }
      downAt = Date.now();
      pttHeld = true;
      if (typeof o.onStart === 'function') o.onStart({ ptt: true });
      return true;
    }

    function onKeyUp(e) {
      if (!pttHeld) return false;
      const keyLow = String((e && e.key) || '').toLowerCase();
      const releasedTrigger = !e || e.code === 'KeyV' || keyLow === 'v' || keyLow === 'alt' || keyLow === 'shift';
      if (!releasedTrigger) return false;
      const heldFor = Date.now() - downAt;
      pttHeld = false;
      downAt = 0;
      if (!listening) return false;
      const mode = getPttMode();
      // Hold-to-talk: releasing after hold threshold stops & sends; quick tap stays live (tap-to-toggle)
      if (mode === 'hold' && heldFor >= threshold) {
        if (typeof o.onStop === 'function') o.onStop();
        else stop(false);
        return true;
      }
      return false;
    }

    return { onKeyDown, onKeyUp, isHeld: () => pttHeld };
  }

  function _onNative(ev) {
    if (!ev || typeof ev !== 'object') return;
    if (!listening || activeBackend !== 'native-mac') return;
    if (ev.sessionId != null && (!activeSessionId || Number(ev.sessionId) !== activeSessionId)) return;
    const t = ev.type;
    if (t === 'ready') {
      confirmed = true;
      if (activeCb && activeCb.onStatus) activeCb.onStatus('');
    } else if (t === 'status') {
      const msg = String(ev.text || '').trim();
      if (activeCb && activeCb.onStatus) activeCb.onStatus(msg);
    } else if (t === 'partial') {
      const txt = String(ev.text || '').trim();
      confirmed = true;
      if (txt) latestText = txt;
      if (activeCb && activeCb.onPartial) activeCb.onPartial(txt);
    } else if (t === 'final') {
      const txt = String(ev.text || '').trim();
      if (txt) {
        latestText = txt;
        deliveredFinal = true;
        if (activeCb && activeCb.onFinal) activeCb.onFinal(txt);
      }
      finishSession(false);
    } else if (t === 'error') {
      errored = true;
      const msg = String(ev.error || 'Voice input failed.');
      if (activeCb && activeCb.onError) activeCb.onError(msg);
      finishSession(false);
    } else if (t === 'end') {
      finishSession(true);
    }
  }

  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        if (listening) stop(true);
        stopSpeaking();
      }
    });
  }
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('pagehide', () => {
      if (listening) stop(true);
      stopSpeaking();
    });
    // Leaving the window while the mic is live: stop listening so it does not keep recording
    // in the background. Only once the mic is confirmed live, because the permission prompt
    // itself takes focus away; and only after a moment, so a click that comes straight back
    // (or into a frame of this page) does not cut the user off. What was heard stays in the box.
    window.addEventListener('blur', () => {
      if (!listening || !confirmed) return;
      const sid = activeSessionId;
      blurTimer = cancelTimer(blurTimer);
      blurTimer = later(() => {
        blurTimer = null;
        if (!listening || activeSessionId !== sid) return;
        let focused = false;
        try { focused = typeof document !== 'undefined' && typeof document.hasFocus === 'function' && document.hasFocus(); } catch (_) {}
        if (!focused) stop(true);
      }, 400);
    });
    window.addEventListener('focus', () => { blurTimer = cancelTimer(blurTimer); });
  }

  window.HXVoice = {
    supported,
    privacyNotice,
    getHotkeyLabel,
    isListening: () => listening,
    isDucked: () => !!duckState.active,
    isSpeakEnabled,
    setSpeakEnabled,
    isAutoSend,
    setAutoSend,
    getVoiceMicId,
    getVoiceMicLabel,
    setVoiceMic,
    listMics,
    isDuckEnabled,
    setDuckEnabled,
    getPttMode,
    setPttMode,
    isBlockedByRecording,
    recordBlockedMessage,
    stopIfRecording,
    duckPlayback,
    restorePlayback,
    parseCommand,
    isHotkeyEvent,
    createPttController,
    start,
    stop,
    speak,
    stopSpeaking,
    stripForSpeech,
    explainError,
    _onNative,
  };
})();
