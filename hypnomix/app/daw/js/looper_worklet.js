/* HypnoMix Studio · Real-Time AudioWorklet Stereo Capture Processor (hx-looper-capture)
 *
 * Runs on the dedicated real-time audio rendering thread (128-sample CoreAudio quanta)
 * so Push 3 60Hz canvas packing and UI updates can NEVER cause audio dropouts, crackles,
 * or sample-timing drift while recording or overdubbing loops.
 *
 * Strict CSP safe: loaded as a same-origin static module ('js/looper_worklet.js').
 */
class HxLooperCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._chunkSize = 256; // 5.3ms at 48kHz for ultra-tight loop stop/start timing
    this._bufL = new Float32Array(this._chunkSize);
    this._bufR = new Float32Array(this._chunkSize);
    this._pos = 0;
    this._peakL = 0;
    this._peakR = 0;
    this._active = false;
    this._chunkStartFrame = 0;

    this.port.onmessage = (ev) => {
      const msg = ev && ev.data;
      if (!msg || typeof msg !== 'object') return;
      if (msg.type === 'active') {
        const next = !!msg.value;
        if (!next && this._pos > 0) {
          this._flush();
        }
        this._active = next;
        if (next) {
          this._pos = 0;
          this._peakL = 0;
          this._peakR = 0;
          this._chunkStartFrame = currentFrame;
        }
      } else if (msg.type === 'flush') {
        if (this._pos > 0) {
          this._flush();
        }
      }
    };
  }

  _flush(nextStartFrame) {
    const n = this._pos;
    if (n <= 0) return;
    const outL = this._bufL.slice(0, n);
    const outR = this._bufR.slice(0, n);
    const pL = this._peakL;
    const pR = this._peakR;
    const sf = this._chunkStartFrame;
    this._pos = 0;
    this._peakL = 0;
    this._peakR = 0;
    this._chunkStartFrame = nextStartFrame != null ? nextStartFrame : currentFrame;
    this.port.postMessage(
      { type: 'chunk', l: outL, r: outR, n, peakL: pL, peakR: pR, startFrame: sf },
      [outL.buffer, outR.buffer]
    );
  }

  process(inputs) {
    if (!this._active) return true;
    const input = inputs && inputs[0];
    if (!input || !input.length) return true;
    const rawL = input[0];
    const rawR = input.length > 1 && input[1] ? input[1] : rawL;
    const lenL = rawL && rawL.length ? rawL.length : 0;
    const lenR = rawR && rawR.length ? rawR.length : 0;
    const len = lenL > lenR ? lenL : lenR;
    if (len <= 0) return true;

    if (this._pos === 0) {
      this._chunkStartFrame = currentFrame;
    }

    for (let i = 0; i < len; i++) {
      const rL = i < lenL ? rawL[i] : 0;
      const rR = i < lenR ? rawR[i] : 0;
      const sL = Number.isFinite(rL) ? rL : 0;
      const sR = Number.isFinite(rR) ? rR : 0;
      const aL = sL < 0 ? -sL : sL;
      const aR = sR < 0 ? -sR : sR;
      if (aL > this._peakL) this._peakL = aL;
      if (aR > this._peakR) this._peakR = aR;
      this._bufL[this._pos] = sL;
      this._bufR[this._pos] = sR;
      this._pos += 1;
      if (this._pos >= this._chunkSize) {
        this._flush(currentFrame + i + 1);
      }
    }
    return true;
  }
}

registerProcessor('hx-looper-capture', HxLooperCaptureProcessor);
