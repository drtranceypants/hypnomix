/**
 * HypnoMix Collab — Multitrack Web Audio Engine
 * Handles sample-accurate stem + take playback, click/count-in, raw AudioWorklet capture,
 * automatic latency compensation, and live input metering.
 */
import {
  alignRecordingToGrid,
  computeWaveformPeaks,
  concatChannelChunks,
  encodeWav24,
} from './wav-encoder.js';

// --- A song that follows its playing ---
const MAX_TEMPO_POINTS = 2000;
const ON_LINE = 2e-4; // beats: a place this close before a beat is on it

/** The last point that starts at or before `value`. `by` is one of sec, beat and bar. */
function pointAt(points, by, value) {
  let lo = 0;
  let hi = points.length - 1;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (points[mid][by] <= value) lo = mid;
    else hi = mid - 1;
  }
  return points[lo];
}

/**
 * A session's tempoMap, ready to use. Null when there is none or it makes no sense: the song then has one steady tempo.
 * It is a list of [second, beat, BPM, beats in a bar, note value of a beat]. The first point is [0, 0, …], beats count
 * on through the whole song, and between two points they are evenly spaced. BPM counts quarter notes, as everywhere.
 */
export function readTempoMap(raw) {
  if (!Array.isArray(raw) || !raw.length || raw.length > MAX_TEMPO_POINTS) return null;
  const points = [];
  for (const p of raw) {
    if (!Array.isArray(p) || p.length !== 5 || !p.every(Number.isFinite)) return null;
    const [sec, beat, bpm, perBar, unit] = p;
    if (!(bpm >= 1 && bpm <= 2000) || !(Number.isInteger(perBar) && perBar >= 1 && perBar <= 64)) return null;
    if (![1, 2, 4, 8, 16, 32, 64].includes(unit)) return null;
    // rate: beats a second from here on. bar and barBeat: where this point's time signature starts
    const point = { sec, beat, bpm, perBar, unit, rate: (bpm * unit) / 240, bar: 1, barBeat: 0 };
    const last = points[points.length - 1];
    if (!last) {
      if (sec !== 0 || beat !== 0) return null;
    } else {
      last.rate = (beat - last.beat) / (sec - last.sec);
      if (!(sec > last.sec && beat > last.beat && sec <= 86400) || !(last.rate > 0.01 && last.rate < 600)) return null;
      point.bar = last.bar;
      point.barBeat = last.barBeat;
      if (perBar !== last.perBar || unit !== last.unit) {
        const bars = (beat - last.barBeat) / last.perBar;
        if (!Number.isInteger(bars)) return null; // a time signature changes on a bar line
        point.bar += bars;
        point.barBeat = beat;
      }
    }
    points.push(point);
  }
  return points;
}

/** The song's first whole bar: a song that starts before it has a short bar 1, whose length and tempo say little. */
function firstWholeBar(points) {
  const next = points.find((p) => p.bar > 1);
  const short = next && next.bar === 2 && points[0].perBar / points[0].unit < next.perBar / next.unit;
  return short ? next : points[0];
}

/** The tempo of a song that has more than one, in short: "about 94 BPM", or "90–120 BPM". Empty for a steady song. */
export function tempoInWords(points) {
  if (!points) return '';
  const from = points.indexOf(firstWholeBar(points));
  const parts = [];
  for (let i = from; i < points.length - 1; i++) {
    parts.push({ bpm: points[i].bpm, sec: points[i + 1].sec - points[i].sec });
  }
  if (!parts.length) return '';
  parts.sort((a, b) => a.bpm - b.bpm);
  const total = parts.reduce((sum, p) => sum + p.sec, 0);
  const average = parts.reduce((sum, p) => sum + p.sec * p.bpm, 0) / total;
  // One slow last bar is not the song: the slowest and the fastest twentieth of it are left out
  const without = (list) => {
    let gone = 0;
    return list.find((p) => (gone += p.sec) > total / 20).bpm;
  };
  const lo = without(parts);
  const hi = without(parts.slice().reverse());
  if (hi - lo < 0.05) return '';
  return hi <= lo * 1.2 ? `about ${Math.round(average)} BPM` : `${Math.round(lo)}–${Math.round(hi)} BPM`;
}

export class CollabAudioEngine {
  constructor(callbacks = {}) {
    this.cb = callbacks;
    this.ctx = null;
    this.masterGain = null;
    this.tracks = new Map(); // id -> { id, kind, buffer, peaks, gain, pan, muted, solo, startSec, offsetMs }
    this.activeSources = new Map(); // id -> { source, gainNode, panNode }

    this.bpm = 120;
    this.timeSigNum = 4;
    this.timeSigDen = 4;
    this.tempoMap = null; // see readTempoMap; with one, bpm and the time signature above only name the song
    this.countInBars = 1;
    this.clickEnabled = true;

    this.isPlaying = false;
    this.isRecording = false;
    this.isCountingIn = false;
    this.playStartCtxTime = 0;
    this.playStartOffsetSec = 0;
    this.currentTimeSec = 0;
    this.durationSec = 30;
    this.loopEnabled = false;
    this.loopStartSec = 0;
    this.loopEndSec = 0;

    // Input & recording state
    this.micStream = null;
    this.micSource = null;
    this.recorderNode = null;
    this.monitorGain = null;
    this.monitorEnabled = false;
    this.inputMode = 'mono-1'; // 'mono-1' | 'mono-2' | 'stereo'
    this.inputChannels = 1;
    this.selectedDeviceId = '';
    this.userCalibrationMs = 0;
    this.recordedChunks = [];
    this.recordPunchInSec = 0;
    this.workletLoaded = false;

    this._clickTimer = null;
    this._clicks = new Set(); // scheduled clicks that can still be called off
    this._nextClickBeat = 0;
    this._rafId = null;
    this._starting = false; // between the Record tap and the count-in
    this._armId = 0;

    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') this._recover();
      });
    }
  }

  /**
   * The audio context, made on first use. Never waits: until the first tap browsers keep it suspended, which is
   * enough to decode and prepare tracks. Sound and recording need unlock().
   */
  ensureContext(sampleRate = 48000) {
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      this.ctx = new AudioCtx({
        latencyHint: 'interactive',
        sampleRate,
      });
      this.masterGain = this.ctx.createGain();
      this.masterGain.gain.value = 0.92;
      this.masterGain.connect(this.ctx.destination);
      this.ctx.addEventListener?.('statechange', () => this._onStateChange());
    }
    return this.ctx;
  }

  /**
   * Start the audio. Call it from a tap or key press, before anything else is awaited.
   * `suspended` is the normal first state; iOS uses `interrupted` after a call, Siri or another app's sound.
   */
  async unlock() {
    const ctx = this.ensureContext();
    if (ctx.state !== 'running') {
      // resume() can hang on iOS while a call is still on, so don't wait for ever
      await Promise.race([ctx.resume().catch(() => {}), new Promise((resolve) => setTimeout(resolve, 2000))]);
    }
    if (ctx.state !== 'running') throw new Error('Audio is not available right now. End any call, then tap again.');
    return ctx;
  }

  _onStateChange() {
    if (this.ctx.state === 'running' || this.ctx.state === 'closed') return;
    if (this.isRecording || this.isCountingIn) {
      // The microphone is gone, so the take ends here. What was played so far is complete.
      this.cb.onInterrupted?.();
    } else if (this.isPlaying && (typeof document === 'undefined' || document.visibilityState === 'visible')) {
      this._recover();
    }
  }

  /** Carry on playing after an interruption, or show that it stopped if the browser wants a new tap. */
  async _recover() {
    if (!this.ctx || !this.isPlaying || this.isRecording || this.ctx.state === 'running') return;
    try {
      await this.unlock();
    } catch {
      if (this.isPlaying && !this.isRecording) this.stop();
    }
  }

  getEstimatedLatencyMs() {
    if (!this.ctx) return 0;
    const base = Number(this.ctx.baseLatency || 0);
    const out = Number(this.ctx.outputLatency || 0);
    return Math.round((base + out) * 1000);
  }

  getTotalLatencyOffsetMs() {
    return this.getEstimatedLatencyMs() + this.userCalibrationMs;
  }

  setTransportConfig({ bpm, timeSigNum, timeSigDen, countInBars, tempoMap }) {
    if (Number.isFinite(bpm) && bpm > 0) this.bpm = bpm;
    if (Number.isInteger(timeSigNum) && timeSigNum >= 1 && timeSigNum <= 64) this.timeSigNum = timeSigNum;
    if ([1, 2, 4, 8, 16, 32, 64].includes(timeSigDen)) this.timeSigDen = timeSigDen;
    if (Number.isFinite(countInBars) && countInBars >= 0) this.countInBars = countInBars;
    if (tempoMap !== undefined) this.tempoMap = readTempoMap(tempoMap);
  }

  _plainBeatSec() {
    return 240 / (this.bpm * (this.timeSigDen || 4));
  }

  /** The beat at a second, counted from 0 at the start of the song. */
  _beatAt(sec) {
    if (!this.tempoMap) return sec / this._plainBeatSec();
    const p = pointAt(this.tempoMap, 'sec', sec);
    return p.beat + (sec - p.sec) * p.rate;
  }

  /** The second of a beat. */
  _beatToSec(beat) {
    if (!this.tempoMap) return beat * this._plainBeatSec();
    const p = pointAt(this.tempoMap, 'beat', beat);
    return p.sec + (beat - p.beat) / p.rate;
  }

  _startsBar(beat) {
    if (!this.tempoMap) return beat % this.timeSigNum === 0;
    const p = pointAt(this.tempoMap, 'beat', beat);
    return (beat - p.barBeat) % p.perBar === 0;
  }

  /** The bar and the beat in it at a second, both from 1. */
  barBeatAt(sec) {
    const beat = this._beatAt(sec);
    if (!this.tempoMap) return { bar: Math.floor(beat / this.timeSigNum) + 1, beat: Math.floor(beat % this.timeSigNum) + 1 };
    const p = pointAt(this.tempoMap, 'beat', beat + ON_LINE);
    const inMeter = beat + ON_LINE - p.barBeat;
    return { bar: p.bar + Math.floor(inMeter / p.perBar), beat: Math.floor(inMeter % p.perBar) + 1 };
  }

  /** The second a bar starts at. Bars count from 1. */
  barToSec(bar) {
    if (!this.tempoMap) return (bar - 1) * this._plainBeatSec() * this.timeSigNum;
    const p = pointAt(this.tempoMap, 'bar', bar);
    return this._beatToSec(p.barBeat + (bar - p.bar) * p.perBar);
  }

  /** How to count in before a second: the bar and the tempo there, and before a short bar 1 those of the first whole bar. */
  _countInAt(sec) {
    if (!this.tempoMap) return { beatSec: this._plainBeatSec(), perBar: this.timeSigNum };
    const whole = firstWholeBar(this.tempoMap);
    const here = pointAt(this.tempoMap, 'beat', this._beatAt(sec) + ON_LINE);
    const p = here.beat < whole.beat ? whole : here;
    return { beatSec: 1 / p.rate, perBar: p.perBar };
  }

  async loadTrackFromArrayBuffer({ id, kind = 'stem', arrayBuffer, startSec = 0, offsetMs = 0 }) {
    const ctx = this.ensureContext();
    const audioBuffer = await ctx.decodeAudioData(arrayBuffer.slice(0));
    const peaks = computeWaveformPeaks(audioBuffer, 1400);
    const track = {
      id,
      kind,
      buffer: audioBuffer,
      peaks,
      durationSec: audioBuffer.duration,
      startSec,
      offsetMs,
      gain: 1.0,
      pan: 0,
      muted: false,
      solo: false,
    };
    this.tracks.set(id, track);
    this._recomputeDuration();
    return track;
  }

  removeTrack(id) {
    this._stopTrackSource(id);
    this.tracks.delete(id);
    this._recomputeDuration();
  }

  clearTracks() {
    this.stop();
    this.tracks.clear();
    this.durationSec = 30;
  }

  _recomputeDuration() {
    let maxEnd = 16;
    for (const t of this.tracks.values()) {
      const end = (t.startSec || 0) + (t.durationSec || 0);
      if (end > maxEnd) maxEnd = end;
    }
    this.durationSec = maxEnd;
  }

  setTrackMix(id, { gain, pan, muted, solo, offsetMs }) {
    const t = this.tracks.get(id);
    if (!t) return;
    if (gain !== undefined) t.gain = gain;
    if (pan !== undefined) t.pan = pan;
    if (muted !== undefined) t.muted = muted;
    if (solo !== undefined) t.solo = solo;
    if (offsetMs !== undefined) t.offsetMs = offsetMs;
    this._refreshActiveMix();
  }

  _isTrackAudible(track) {
    const anySolo = Array.from(this.tracks.values()).some((t) => t.solo);
    if (anySolo) return track.solo && !track.muted;
    return !track.muted;
  }

  _refreshActiveMix() {
    if (!this.ctx) return;
    const now = this.ctx.currentTime;
    for (const [id, active] of this.activeSources.entries()) {
      const t = this.tracks.get(id);
      if (!t) continue;
      const targetGain = this._isTrackAudible(t) ? t.gain : 0;
      active.gainNode.gain.setTargetAtTime(targetGain, now, 0.015);
      if (active.panNode) {
        active.panNode.pan.setTargetAtTime(t.pan || 0, now, 0.015);
      }
    }
  }

  async listInputDevices() {
    if (!navigator.mediaDevices?.enumerateDevices) return [];
    const devices = await navigator.mediaDevices.enumerateDevices();
    return devices.filter((d) => d.kind === 'audioinput');
  }

  async armInput({ deviceId = '', inputMode = 'mono-1' } = {}) {
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error('The microphone only works on a secure (https) link.');
    }
    await this.unlock();
    this.disarmInput();
    const armId = this._armId;
    if (!this.workletLoaded) {
      await this.ctx.audioWorklet.addModule(new URL('./recorder-worklet.js', import.meta.url));
      this.workletLoaded = true;
    }

    this.inputMode = inputMode;
    this.inputChannels = inputMode === 'stereo' ? 2 : 1;

    const constraints = {
      audio: {
        deviceId: deviceId ? { exact: deviceId } : undefined,
        // Request 2 channels from the interface so Input 2 (e.g. Hi-Z guitar) is accessible
        channelCount: { ideal: 2 },
        sampleRate: { ideal: this.ctx.sampleRate },
        // CRITICAL: Disable browser voice-call DSP so guitars/vocals stay raw & clean
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
      video: false,
    };

    const stream = await navigator.mediaDevices.getUserMedia(constraints);
    if (armId !== this._armId) {
      for (const track of stream.getTracks()) track.stop(); // armed again or let go of meanwhile
      throw new Error('The microphone was changed. Tap again.');
    }
    this.micStream = stream;
    this.selectedDeviceId = deviceId;
    for (const track of stream.getAudioTracks()) {
      track.addEventListener('ended', () => { // unplugged, or permission taken away
        if (this.micStream !== stream) return;
        if (this.isRecording || this.isCountingIn) this.cb.onInterrupted?.();
        this.disarmInput();
        this.cb.onDisarmed?.();
      });
    }

    this.micSource = this.ctx.createMediaStreamSource(this.micStream);
    this.recorderNode = new AudioWorkletNode(this.ctx, 'hypno-recorder-processor', {
      numberOfInputs: 1,
      numberOfOutputs: 0,
      channelCount: 2,
      channelCountMode: 'max',
    });
    this.recorderNode.port.postMessage({ type: 'config', inputMode: this.inputMode });

    this.recorderNode.port.onmessage = (event) => {
      const msg = event.data;
      if (msg.type === 'meter') {
        this.cb.onMeter?.(msg.peak, msg.rms);
      } else if (msg.type === 'chunk' && this.isRecording) {
        this.recordedChunks.push(msg.buffers);
      }
    };

    this.micSource.connect(this.recorderNode);

    this.monitorGain = this.ctx.createGain();
    this.monitorGain.gain.value = this.monitorEnabled ? 0.85 : 0;
    this.micSource.connect(this.monitorGain);
    this.monitorGain.connect(this.masterGain);

    return {
      sampleRate: this.ctx.sampleRate,
      estimatedLatencyMs: this.getEstimatedLatencyMs(),
      devices: await this.listInputDevices(),
    };
  }

  disarmInput() {
    this._armId += 1;
    if (this.micSource) {
      try {
        this.micSource.disconnect();
      } catch {}
      this.micSource = null;
    }
    if (this.recorderNode) {
      try {
        this.recorderNode.disconnect();
      } catch {}
      this.recorderNode = null;
    }
    if (this.monitorGain) {
      try {
        this.monitorGain.disconnect();
      } catch {}
      this.monitorGain = null;
    }
    if (this.micStream) {
      for (const tr of this.micStream.getTracks()) tr.stop();
      this.micStream = null;
    }
  }

  setInputMode(inputMode) {
    this.inputMode = inputMode;
    this.inputChannels = inputMode === 'stereo' ? 2 : 1;
    this.recorderNode?.port.postMessage({ type: 'config', inputMode });
  }

  setMonitorEnabled(enabled) {
    this.monitorEnabled = Boolean(enabled);
    if (this.monitorGain && this.ctx) {
      this.monitorGain.gain.setTargetAtTime(this.monitorEnabled ? 0.85 : 0, this.ctx.currentTime, 0.015);
    }
  }

  seek(sec) {
    const clamped = Math.max(0, Math.min(this.durationSec, sec));
    this.currentTimeSec = clamped;
    if (this.isPlaying && !this.isRecording) this._jumpTo(clamped);
    this.cb.onTimeUpdate?.(this.currentTimeSec);
  }

  /** Move everything that is sounding, click included, to another place in the song. */
  _jumpTo(sec) {
    this._stopAllSources();
    this._startSourcesFrom(sec);
    this._startClickLoop();
    this.currentTimeSec = sec;
  }

  async play(fromSec = this.currentTimeSec) {
    await this.unlock();
    if (this.isPlaying) this.stop();
    this.currentTimeSec = Math.max(0, fromSec);
    this.isPlaying = true;
    this._startSourcesFrom(this.currentTimeSec);
    this._startClickLoop();
    this._startPlayheadLoop();
    this.cb.onTransportChange?.({ isPlaying: true, isRecording: this.isRecording });
  }

  async startRecording(fromSec = this.currentTimeSec) {
    if (this._starting || this.isCountingIn || this.isRecording) return; // a second tap while getting ready
    this._starting = true;
    try {
      await this.unlock();
      if (!this.recorderNode) {
        await this.armInput({ deviceId: this.selectedDeviceId, inputMode: this.inputMode });
      }
    } finally {
      this._starting = false;
    }
    if (this.isPlaying) this.stop();

    const punchInSec = Math.max(0, fromSec);
    this.recordPunchInSec = punchInSec;
    this.recordedChunks = [];

    const { beatSec, perBar } = this._countInAt(punchInSec);
    const countInBeats = this.countInBars * perBar;

    if (countInBeats > 0) {
      this.isCountingIn = true;
      const startWhen = this.ctx.currentTime + 0.08;
      for (let i = 0; i < countInBeats; i++) {
        const accent = i % perBar === 0;
        this._scheduleClick(startWhen + i * beatSec, accent);
      }
      this.cb.onCountIn?.({ beats: countInBeats, beatSec });

      const countInMs = Math.round((countInBeats * beatSec + 0.08) * 1000);
      await new Promise((resolve) => {
        this._endCountIn = resolve;
        this._countInTimeout = setTimeout(resolve, countInMs);
      });
      if (!this.isCountingIn) return; // cancelled
      this.isCountingIn = false;
    }
    if (!this.recorderNode) throw new Error('The microphone was disconnected.');

    this.currentTimeSec = punchInSec;
    this.isPlaying = true;
    this.isRecording = true;

    this.recorderNode.port.postMessage({ type: 'start', inputMode: this.inputMode });
    this._startSourcesFrom(punchInSec);
    this._startClickLoop();
    this._startPlayheadLoop();
    this.cb.onTransportChange?.({ isPlaying: true, isRecording: true });
  }

  stopRecording() {
    if (this.isCountingIn) {
      this.stop();
      return null;
    }
    if (!this.isRecording) return null;

    this.isRecording = false;
    this.recorderNode?.port.postMessage({ type: 'stop' });
    this.stop();

    const sampleRate = this.ctx?.sampleRate || 48000;
    const rawChannels = concatChannelChunks(this.recordedChunks, this.inputChannels);
    const totalLatencyMs = this.getTotalLatencyOffsetMs();
    const aligned = alignRecordingToGrid(rawChannels, {
      sampleRate,
      punchInSec: this.recordPunchInSec,
      latencyOffsetMs: totalLatencyMs,
      alignedToBar1: true,
    });
    const wavBuffer = encodeWav24(aligned, sampleRate);
    const rawDurationSec = (rawChannels[0]?.length || 0) / sampleRate;

    this.recordedChunks = [];
    return {
      wavBuffer,
      sampleRate,
      channels: this.inputChannels,
      punchInSec: this.recordPunchInSec,
      durationSec: rawDurationSec,
      alignedDurationSec: (aligned[0]?.length || 0) / sampleRate,
      offsetMs: totalLatencyMs,
      alignedToBar1: true,
    };
  }

  stop() {
    if (this.isCountingIn) {
      this.isCountingIn = false;
      clearTimeout(this._countInTimeout);
      this._endCountIn?.(); // let startRecording() return instead of waiting for ever
    }
    this.isPlaying = false;
    this._stopAllSources();
    this._stopClickLoop();
    if (this._rafId) {
      cancelAnimationFrame(this._rafId);
      this._rafId = null;
    }
    this.cb.onTransportChange?.({ isPlaying: false, isRecording: this.isRecording });
  }

  _startSourcesFrom(offsetSec) {
    const now = this.ctx.currentTime + 0.03;
    this.playStartCtxTime = now;
    this.playStartOffsetSec = offsetSec;

    for (const track of this.tracks.values()) {
      const source = this.ctx.createBufferSource();
      source.buffer = track.buffer;

      const gainNode = this.ctx.createGain();
      gainNode.gain.value = this._isTrackAudible(track) ? track.gain : 0;

      const panNode = this.ctx.createStereoPanner ? this.ctx.createStereoPanner() : null;
      if (panNode) {
        panNode.pan.value = track.pan || 0;
        source.connect(panNode);
        panNode.connect(gainNode);
      } else {
        source.connect(gainNode);
      }
      gainNode.connect(this.masterGain);

      const trackStart = (track.startSec || 0) + (track.offsetMs || 0) / 1000;
      if (offsetSec >= trackStart) {
        const bufferOffset = offsetSec - trackStart;
        if (bufferOffset < track.buffer.duration) {
          source.start(now, bufferOffset);
          this.activeSources.set(track.id, { source, gainNode, panNode });
        }
      } else {
        const delay = trackStart - offsetSec;
        source.start(now + delay, 0);
        this.activeSources.set(track.id, { source, gainNode, panNode });
      }
    }
  }

  _stopTrackSource(id) {
    const active = this.activeSources.get(id);
    if (!active) return;
    try {
      active.source.stop();
      active.source.disconnect();
    } catch {}
    this.activeSources.delete(id);
  }

  _stopAllSources() {
    for (const id of Array.from(this.activeSources.keys())) {
      this._stopTrackSource(id);
    }
  }

  _scheduleClick(when, accent = false) {
    if (!this.ctx) return;
    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.type = 'triangle';
    osc.frequency.setValueAtTime(accent ? 1320 : 880, when);
    gain.gain.setValueAtTime(0.001, when);
    gain.gain.exponentialRampToValueAtTime(accent ? 0.28 : 0.16, when + 0.004);
    gain.gain.exponentialRampToValueAtTime(0.0001, when + 0.055);
    osc.connect(gain);
    gain.connect(this.masterGain);
    osc.start(when);
    osc.stop(when + 0.06);
    this._clicks.add(osc);
    osc.onended = () => this._clicks.delete(osc);
  }

  _startClickLoop() {
    this._stopClickLoop();
    this._nextClickBeat = Math.ceil(this._beatAt(this.playStartOffsetSec) - (this.tempoMap ? ON_LINE : 0));

    const loopEnd = this._loopActive() ? this.loopEndSec : Infinity;

    const schedule = () => {
      if (!this.isPlaying || !this.clickEnabled || !this.ctx) return;
      const elapsed = Math.max(0, this.ctx.currentTime - this.playStartCtxTime);
      const songPos = this.playStartOffsetSec + elapsed;
      const lookahead = songPos + 0.25;

      while (this._beatToSec(this._nextClickBeat) <= lookahead) {
        const beatTime = this._beatToSec(this._nextClickBeat);
        if (beatTime > loopEnd - 0.005) return; // the beat on the loop's end is the first beat of the next round
        const when = this.playStartCtxTime + (beatTime - this.playStartOffsetSec);
        if (when >= this.ctx.currentTime - 0.01) {
          const accent = this._startsBar(this._nextClickBeat);
          this._scheduleClick(Math.max(when, this.ctx.currentTime), accent);
        }
        this._nextClickBeat++;
      }
    };
    schedule(); // at once: the first beat may be only 30 ms away
    this._clickTimer = setInterval(schedule, 50);
  }

  _stopClickLoop() {
    if (this._clickTimer) {
      clearInterval(this._clickTimer);
      this._clickTimer = null;
    }
    // Clicks are scheduled a little ahead. Without this they would still sound at the old place in the song.
    for (const osc of this._clicks) {
      try {
        osc.stop();
        osc.disconnect();
      } catch {}
    }
    this._clicks.clear();
  }

  _loopActive() {
    return this.loopEnabled && !this.isRecording && this.loopEndSec > this.loopStartSec + 0.2;
  }

  setLoop({ enabled, startSec, endSec }) {
    this.loopEnabled = Boolean(enabled);
    this.loopStartSec = Math.max(0, startSec);
    this.loopEndSec = endSec;
    if (this.isPlaying && !this.isRecording) this._startClickLoop();
  }

  _startPlayheadLoop() {
    const tick = () => {
      if (!this.isPlaying || !this.ctx) return;
      const elapsed = Math.max(0, this.ctx.currentTime - this.playStartCtxTime);
      const pos = this.playStartOffsetSec + elapsed;
      this.currentTimeSec = pos;

      if (this._loopActive()) {
        if (pos >= this.loopEndSec) this._jumpTo(this.loopStartSec);
      } else if (!this.isRecording && pos >= this.durationSec) {
        this.stop();
        this.currentTimeSec = 0;
        this.cb.onTimeUpdate?.(0);
        return;
      }

      this.cb.onTimeUpdate?.(this.currentTimeSec);
      this._rafId = requestAnimationFrame(tick);
    };
    this._rafId = requestAnimationFrame(tick);
  }
}
