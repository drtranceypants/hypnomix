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
    this._poolCap = 16;
    this._poolL = new Array(this._poolCap);
    this._poolR = new Array(this._poolCap);
    this._poolMsg = new Array(this._poolCap);
    this._poolLen = this._poolCap;
    for (let i = 0; i < this._poolCap; i++) {
      const l = new Float32Array(this._chunkSize);
      const r = new Float32Array(this._chunkSize);
      this._poolL[i] = l;
      this._poolR[i] = r;
      this._poolMsg[i] = { type: 'chunk', l, r, n: 0, peakL: 0, peakR: 0, startFrame: 0 };
    }
    this._bufL = new Float32Array(this._chunkSize);
    this._bufR = new Float32Array(this._chunkSize);
    this._curMsg = { type: 'chunk', l: this._bufL, r: this._bufR, n: 0, peakL: 0, peakR: 0, startFrame: 0 };
    this._transfer = [null, null];
    this._pos = 0;
    this._peakL = 0;
    this._peakR = 0;
    this._active = false;
    this._chunkStartFrame = 0;

    this.port.onmessage = (ev) => {
      const msg = ev && ev.data;
      if (!msg || typeof msg !== 'object') return;
      if (msg.type === 'recycle') {
        const rl = msg.l;
        const rr = msg.r;
        if (
          this._poolLen < this._poolCap &&
          rl && rr &&
          rl.length === this._chunkSize &&
          rr.length === this._chunkSize
        ) {
          const idx = this._poolLen++;
          this._poolL[idx] = rl;
          this._poolR[idx] = rr;
          let slotMsg = this._poolMsg[idx];
          if (!slotMsg) {
            slotMsg = { type: 'chunk', l: rl, r: rr, n: 0, peakL: 0, peakR: 0, startFrame: 0 };
            this._poolMsg[idx] = slotMsg;
          } else {
            slotMsg.l = rl;
            slotMsg.r = rr;
          }
        }
        return;
      }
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
    const pL = this._peakL;
    const pR = this._peakR;
    const sf = this._chunkStartFrame;
    this._pos = 0;
    this._peakL = 0;
    this._peakR = 0;
    this._chunkStartFrame = nextStartFrame != null ? nextStartFrame : currentFrame;

    if (n === this._chunkSize) {
      // Zero-GC fast path on real-time audio thread: transfer current pre-allocated buffers
      // directly and pop the next recycled pair from the pool (no .slice() or object allocation).
      const outL = this._bufL;
      const outR = this._bufR;
      const msg = this._curMsg;
      if (this._poolLen > 0) {
        const idx = --this._poolLen;
        this._bufL = this._poolL[idx];
        this._bufR = this._poolR[idx];
        this._curMsg = this._poolMsg[idx];
        this._poolL[idx] = null;
        this._poolR[idx] = null;
      } else {
        this._bufL = new Float32Array(this._chunkSize);
        this._bufR = new Float32Array(this._chunkSize);
        this._curMsg = { type: 'chunk', l: this._bufL, r: this._bufR, n: 0, peakL: 0, peakR: 0, startFrame: 0 };
      }
      msg.l = outL;
      msg.r = outR;
      msg.n = n;
      msg.peakL = pL;
      msg.peakR = pR;
      msg.startFrame = sf;
      this._transfer[0] = outL.buffer;
      this._transfer[1] = outR.buffer;
      this.port.postMessage(msg, this._transfer);
      this._transfer[0] = null;
      this._transfer[1] = null;
      return;
    }

    // Explicit partial flush (stop/flush command only, never hit during steady-state process()):
    // emit exact-length buffers so callers inspecting l.length see exact sample count.
    const outL = this._bufL.slice(0, n);
    const outR = this._bufR.slice(0, n);
    this._transfer[0] = outL.buffer;
    this._transfer[1] = outR.buffer;
    this.port.postMessage(
      { type: 'chunk', l: outL, r: outR, n, peakL: pL, peakR: pR, startFrame: sf },
      this._transfer
    );
    this._transfer[0] = null;
    this._transfer[1] = null;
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

    let pos = this._pos;
    if (pos === 0) {
      this._chunkStartFrame = currentFrame;
    }

    let peakL = this._peakL;
    let peakR = this._peakR;
    let bufL = this._bufL;
    let bufR = this._bufR;
    const chunkSize = this._chunkSize;

    for (let i = 0; i < len; i++) {
      const rL = i < lenL ? rawL[i] : 0;
      const rR = i < lenR ? rawR[i] : 0;
      const sL = (rL - rL === 0) ? rL : 0;
      const sR = (rR - rR === 0) ? rR : 0;
      const aL = sL < 0 ? -sL : sL;
      const aR = sR < 0 ? -sR : sR;
      if (aL > peakL) peakL = aL;
      if (aR > peakR) peakR = aR;
      bufL[pos] = sL;
      bufR[pos] = sR;
      pos += 1;
      if (pos >= chunkSize) {
        this._pos = pos;
        this._peakL = peakL;
        this._peakR = peakR;
        this._flush(currentFrame + i + 1);
        pos = this._pos;
        peakL = this._peakL;
        peakR = this._peakR;
        bufL = this._bufL;
        bufR = this._bufR;
      }
    }
    this._pos = pos;
    this._peakL = peakL;
    this._peakR = peakR;
    return true;
  }
}

registerProcessor('hx-looper-capture', HxLooperCaptureProcessor);
