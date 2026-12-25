/**
 * Raw PCM AudioWorkletProcessor for studio-grade browser overdub recording.
 * Captures uncompressed 32-bit float samples directly on the audio render thread
 * and streams peak/RMS metering back to the UI without MediaRecorder lossy encoding.
 */
class HypnoRecorderProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._recording = false;
    this._channels = 1;
    this._inputMode = 'mono-1'; // 'mono-1' | 'mono-2' | 'stereo'
    this._meterCounter = 0;
    this._peak = 0;
    this._sumSq = 0;
    this._samples = 0;

    this.port.onmessage = (event) => {
      const msg = event.data || {};
      if (msg.type === 'config') {
        this._inputMode = msg.inputMode || 'mono-1';
        this._channels = this._inputMode === 'stereo' ? 2 : 1;
      } else if (msg.type === 'start') {
        this._inputMode = msg.inputMode || this._inputMode;
        this._channels = this._inputMode === 'stereo' ? 2 : 1;
        this._recording = true;
      } else if (msg.type === 'stop') {
        this._recording = false;
        this.port.postMessage({ type: 'stopped' });
      }
    };
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;

    const ch0 = input[0];
    if (!ch0 || ch0.length === 0) return true;
    const ch1 = input[1] || ch0;
    const meterSrc = this._inputMode === 'mono-2' ? ch1 : ch0;

    const numFrames = meterSrc.length;
    for (let i = 0; i < numFrames; i++) {
      const s = meterSrc[i];
      const abs = s < 0 ? -s : s;
      if (abs > this._peak) this._peak = abs;
      this._sumSq += s * s;
    }
    this._samples += numFrames;
    this._meterCounter++;

    if (this._meterCounter >= 8) {
      const rms = Math.sqrt(this._sumSq / Math.max(1, this._samples));
      this.port.postMessage({
        type: 'meter',
        peak: this._peak,
        rms,
      });
      this._peak = 0;
      this._sumSq = 0;
      this._samples = 0;
      this._meterCounter = 0;
    }

    if (this._recording) {
      const buffers = [];
      const transfer = [];
      if (this._inputMode === 'stereo') {
        const left = new Float32Array(ch0.length);
        const right = new Float32Array(ch1.length);
        left.set(ch0);
        right.set(ch1);
        buffers.push(left, right);
        transfer.push(left.buffer, right.buffer);
      } else {
        const src = this._inputMode === 'mono-2' ? ch1 : ch0;
        const copy = new Float32Array(src.length);
        copy.set(src);
        buffers.push(copy);
        transfer.push(copy.buffer);
      }
      this.port.postMessage({ type: 'chunk', buffers }, transfer);
    }

    return true;
  }
}

registerProcessor('hypno-recorder-processor', HypnoRecorderProcessor);
