/* HypnoMix AI Assistant Voice Mode (served at /voice.js).
 * Zero idle overhead: creates no audio/speech handles until the user clicks the mic button.
 * Tier 1: Native macOS Speech framework bridge (Hypnomix.app WKWebView -> webkit.messageHandlers.hxVoice).
 * Tier 2: Browser Web Speech API (SpeechRecognition / webkitSpeechRecognition on Chrome, Edge, Safari, Windows).
 * Optional Read Replies Aloud via window.speechSynthesis with automatic barge-in when the user speaks.
 * Safety: Voice Mode only transcribes prompts and reads replies aloud; mutating approvals still require an explicit click.
 */
(function () {
  'use strict';
  const SPEAK_KEY = 'hx.assistant.speak';
  const SpeechCtor = (typeof window !== 'undefined')
    ? (window.SpeechRecognition || window.webkitSpeechRecognition || null)
    : null;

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

  function later(fn, ms) {
    return typeof setTimeout === 'function' ? setTimeout(fn, ms) : null;
  }
  function cancelTimer(t) {
    if (t != null && typeof clearTimeout === 'function') clearTimeout(t);
    return null;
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
    return typeof SpeechCtor === 'function';
  }

  function hasTts() {
    try {
      return !!(typeof window !== 'undefined' && window.speechSynthesis && typeof window.SpeechSynthesisUtterance === 'function');
    } catch (_) {
      return false;
    }
  }

  function supported() {
    if (hasNativeBridge()) return { ok: true, backend: 'native-mac', tts: hasTts() };
    if (hasWebSpeech()) return { ok: true, backend: 'web-speech', tts: hasTts() };
    return { ok: false, backend: 'none', tts: hasTts() };
  }

  function isSpeakEnabled() {
    try {
      return typeof localStorage !== 'undefined' && localStorage.getItem(SPEAK_KEY) === '1';
    } catch (_) {
      return false;
    }
  }

  function setSpeakEnabled(on) {
    const val = !!on;
    try {
      if (typeof localStorage !== 'undefined') localStorage.setItem(SPEAK_KEY, val ? '1' : '0');
    } catch (_) {}
    if (!val) stopSpeaking();
    return val;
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
    try {
      const synth = window.speechSynthesis;
      synth.cancel();
      // Safari leaves the synthesizer paused after the page was hidden, and then speaks nothing.
      if (synth.paused && typeof synth.resume === 'function') synth.resume();
      const u = new window.SpeechSynthesisUtterance(clean);
      u.rate = 1.04;
      u.pitch = 1.0;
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
      try {
        window.webkit.messageHandlers.hxVoice.postMessage({
          op: 'start',
          sessionId: sid,
          lang: (typeof navigator !== 'undefined' && navigator.language) ? navigator.language : 'en-US',
        });
        if (activeCb.onStart) activeCb.onStart('native-mac');
        return true;
      } catch (err) {
        listening = false;
        activeBackend = null;
        activeSessionId = 0;
        const msg = (err && err.message) ? err.message : 'Could not start macOS Speech Recognition.';
        if (activeCb.onError) activeCb.onError(msg);
        activeCb = null;
        return false;
      }
    }

    let r = null;
    try {
      r = new SpeechCtor();
      r.continuous = false;
      r.interimResults = true;
      r.maxAlternatives = 1;
      r.lang = (typeof navigator !== 'undefined' && navigator.language) ? navigator.language : 'en-US';
      recog = r;
      listening = true;
      activeBackend = 'web-speech';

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
    if (!listening) return;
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
    isListening: () => listening,
    isSpeakEnabled,
    setSpeakEnabled,
    start,
    stop,
    speak,
    stopSpeaking,
    stripForSpeech,
    _onNative,
  };
})();
