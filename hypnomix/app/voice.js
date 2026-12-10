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
      window.speechSynthesis.cancel();
      const u = new window.SpeechSynthesisUtterance(clean);
      u.rate = 1.04;
      u.pitch = 1.0;
      window.speechSynthesis.speak(u);
      return true;
    } catch (_) {
      return false;
    }
  }

  function explainError(code, fallback) {
    const c = String(code || '').toLowerCase();
    if (c === 'not-allowed' || c === 'service-not-allowed') {
      return 'Microphone or speech permission was blocked. Allow microphone access in System Settings or browser permissions and try again.';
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
    const shouldDeliver = deliverPartial && !deliveredFinal && !!text;
    listening = false;
    activeBackend = null;
    recog = null;
    activeCb = null;
    activeSessionId = 0;
    latestText = '';
    deliveredFinal = false;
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

    try {
      const r = new SpeechCtor();
      r.continuous = false;
      r.interimResults = true;
      r.maxAlternatives = 1;
      r.lang = (typeof navigator !== 'undefined' && navigator.language) ? navigator.language : 'en-US';
      recog = r;
      listening = true;
      activeBackend = 'web-speech';

      r.onstart = () => {
        if (activeCb && activeCb.onStart) activeCb.onStart('web-speech');
      };
      r.onresult = (ev) => {
        let finalStr = '';
        let interimStr = '';
        for (let i = 0; i < ev.results.length; i++) {
          const res = ev.results[i];
          const alt = res && res[0] ? String(res[0].transcript || '') : '';
          if (res && res.isFinal) finalStr += alt;
          else interimStr += alt;
        }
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
        const msg = explainError(ev && ev.error, ev && ev.message);
        if (msg && activeCb && activeCb.onError) activeCb.onError(msg);
      };
      r.onend = () => {
        finishSession(true);
      };
      r.start();
      return true;
    } catch (err) {
      listening = false;
      activeBackend = null;
      recog = null;
      const msg = (err && err.message) ? err.message : 'Could not start speech recognition.';
      if (activeCb && activeCb.onError) activeCb.onError(msg);
      activeCb = null;
      return false;
    }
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
    if (r) {
      try {
        if (abortOnly && typeof r.abort === 'function') r.abort();
        else if (typeof r.stop === 'function') r.stop();
      } catch (_) {}
    }
    if (abortOnly) finishSession(false);
  }

  function _onNative(ev) {
    if (!ev || typeof ev !== 'object') return;
    if (ev.sessionId != null && (!activeSessionId || Number(ev.sessionId) !== activeSessionId)) return;
    const t = ev.type;
    if (t === 'partial') {
      const txt = String(ev.text || '').trim();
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
