/**
 * 24-bit PCM WAV encoder with latency offset compensation and bar-1 grid alignment.
 * Pure ES module (works in browser and Node tests).
 */

/**
 * Concatenate an array of Float32Array chunks per channel into contiguous Float32Arrays.
 * @param {Float32Array[][]} chunks - Array of per-chunk channel arrays
 * @param {number} channels - 1 or 2
 * @returns {Float32Array[]}
 */
export function concatChannelChunks(chunks, channels = 1) {
  let totalFrames = 0;
  for (const chunk of chunks) {
    if (chunk && chunk[0]) totalFrames += chunk[0].length;
  }
  const out = Array.from({ length: channels }, () => new Float32Array(totalFrames));
  let offset = 0;
  for (const chunk of chunks) {
    if (!chunk || !chunk[0]) continue;
    const len = chunk[0].length;
    for (let c = 0; c < channels; c++) {
      const src = chunk[c] || chunk[0];
      out[c].set(src, offset);
    }
    offset += len;
  }
  return out;
}

/**
 * Align recorded channel buffers to bar 1 (t = 0) while compensating for round-trip latency.
 *
 * If punchInSec = 10.0 and latencyOffsetMs = 45:
 *   - Recording started at t = 10.0s, but the audio arrived 45ms late in the buffer.
 *   - We shift the audio earlier by 45ms so the performer's downbeat lands at t = 10.0s.
 *   - If alignedToBar1 is true, we prepend silence so the output WAV starts cleanly at t = 0.0s.
 *
 * @param {Float32Array[]} channelData
 * @param {object} opts
 * @param {number} opts.sampleRate
 * @param {number} [opts.punchInSec=0]
 * @param {number} [opts.latencyOffsetMs=0] - Positive shifts recorded audio EARLIER (compensates input+output latency)
 * @param {boolean} [opts.alignedToBar1=true]
 * @returns {Float32Array[]}
 */
export function alignRecordingToGrid(channelData, opts) {
  const sampleRate = opts.sampleRate || 48000;
  const punchInSec = Math.max(0, Number(opts.punchInSec) || 0);
  const latencyOffsetMs = Number(opts.latencyOffsetMs) || 0;
  const alignedToBar1 = opts.alignedToBar1 !== false;

  const channels = channelData.length;
  const srcFrames = channelData[0]?.length || 0;
  if (srcFrames === 0) {
    return Array.from({ length: channels }, () => new Float32Array(0));
  }

  const latencyFrames = Math.round((latencyOffsetMs / 1000) * sampleRate);
  const punchFrames = alignedToBar1 ? Math.round(punchInSec * sampleRate) : 0;

  // Target start index in the output buffer for src[0]
  const destStart = punchFrames - latencyFrames;
  const trimStart = destStart < 0 ? -destStart : 0;
  const writeStart = destStart > 0 ? destStart : 0;
  const copyFrames = Math.max(0, srcFrames - trimStart);
  const totalFrames = writeStart + copyFrames;

  const out = Array.from({ length: channels }, () => new Float32Array(totalFrames));
  for (let c = 0; c < channels; c++) {
    if (copyFrames > 0) {
      out[c].set(channelData[c].subarray(trimStart, trimStart + copyFrames), writeStart);
    }
  }
  return out;
}

/**
 * Encode channel Float32Arrays to a standard 24-bit signed little-endian PCM WAV ArrayBuffer.
 * @param {Float32Array[]} channelData
 * @param {number} sampleRate
 * @returns {ArrayBuffer}
 */
export function encodeWav24(channelData, sampleRate = 48000) {
  const numChannels = channelData.length;
  const numFrames = channelData[0]?.length || 0;
  const bytesPerSample = 3; // 24-bit PCM
  const blockAlign = numChannels * bytesPerSample;
  const byteRate = sampleRate * blockAlign;
  const dataBytes = numFrames * blockAlign;
  const buffer = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buffer);

  const writeStr = (offset, str) => {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + dataBytes, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true); // PCM fmt chunk size
  view.setUint16(20, 1, true); // AudioFormat = 1 (PCM)
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, byteRate, true);
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, 24, true); // BitsPerSample
  writeStr(36, 'data');
  view.setUint32(40, dataBytes, true);

  let pos = 44;
  for (let i = 0; i < numFrames; i++) {
    for (let c = 0; c < numChannels; c++) {
      let s = channelData[c][i];
      if (s > 1) s = 1;
      else if (s < -1) s = -1;
      // Scale to signed 24-bit integer [-8388608, 8388607]
      const val = s < 0 ? Math.round(s * 0x800000) : Math.round(s * 0x7fffff);
      view.setUint8(pos, val & 0xff);
      view.setUint8(pos + 1, (val >> 8) & 0xff);
      view.setUint8(pos + 2, (val >> 16) & 0xff);
      pos += 3;
    }
  }

  return buffer;
}

/**
 * Compute downsampled peak envelope for waveform rendering.
 * @param {AudioBuffer | { getChannelData: (c: number) => Float32Array, length: number }} audioBuffer
 * @param {number} buckets
 * @returns {Float32Array}
 */
export function computeWaveformPeaks(audioBuffer, buckets = 1200) {
  const ch0 = audioBuffer.getChannelData(0);
  const len = ch0.length;
  const out = new Float32Array(buckets);
  if (len === 0) return out;
  const step = Math.max(1, Math.floor(len / buckets));
  for (let b = 0; b < buckets; b++) {
    const start = b * step;
    const end = Math.min(len, start + step);
    let max = 0;
    for (let i = start; i < end; i++) {
      const a = ch0[i] < 0 ? -ch0[i] : ch0[i];
      if (a > max) max = a;
    }
    out[b] = max;
  }
  return out;
}
