/** Talking to a session, for both the desktop page (app.js) and the phone page (mobile.js). */

/** A request that failed. `status` is 0 when nothing answered (no connection). */
export class ApiError extends Error {
  constructor(message, { status = 0, data = {}, retryAfterSec = 0 } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
    this.retryAfterSec = retryAfterSec;
  }

  get offline() {
    return this.status === 0;
  }

  /** The session wants a passcode, or the one sent was wrong. */
  get locked() {
    return (this.status === 401 || this.status === 403) && Boolean(this.data.requiresPasscode);
  }
}

const randomHex = (bytes) =>
  Array.from(crypto.getRandomValues(new Uint8Array(bytes)), (b) => b.toString(16).padStart(2, '0')).join('');

export const newId = (prefix) => `${prefix}_${Date.now().toString(36)}_${randomHex(6)}`;

/**
 * Who this browser is: a public `id` that others see, and a secret `token` that proves a note is ours when we
 * change or remove it. Kept in `storage` (localStorage or sessionStorage) when the browser allows it.
 */
export function clientIdentity(prefix, storage) {
  const load = (name, make) => {
    const key = `hx_collab_${prefix}_${name}`;
    try {
      const store = storage();
      const saved = store.getItem(key);
      if (saved) return saved;
      const made = make();
      store.setItem(key, made);
      return made;
    } catch {
      return make();
    }
  };
  return {
    id: load('id', () => newId(prefix)),
    token: load('token', () => randomHex(16)),
    /** The server says another device is using this id. */
    renewId() {
      this.id = newId(prefix);
      try {
        storage().setItem(`hx_collab_${prefix}_id`, this.id);
      } catch {
        // Not saved: good for this visit
      }
    },
  };
}

export class SessionApi {
  /** `prefix` is /api/sessions on the web, or the studio computer's own path on its Wi-Fi. */
  constructor({ prefix = '/api/sessions', client }) {
    this.prefix = prefix;
    this.client = client;
    this.sessionId = '';
    this.passcode = ''; // only ever in memory
    this.hostToken = '';
  }

  url(path = '') {
    return `${this.prefix}/${encodeURIComponent(this.sessionId)}${path}`;
  }

  headers(extra = {}) {
    const headers = { 'X-Client-Token': this.client.token, ...extra };
    // Headers only carry plain characters. No session has a passcode with others, so it can't be right.
    if (this.passcode && /^[\x20-\x7e]*$/.test(this.passcode)) headers['X-Session-Passcode'] = this.passcode;
    if (this.hostToken) headers['X-Host-Token'] = this.hostToken;
    return headers;
  }

  async request(url, { timeoutMs = 0, headers, ...options } = {}) {
    const stop = new AbortController();
    const timer = timeoutMs ? setTimeout(() => stop.abort(), timeoutMs) : 0;
    try {
      const res = await fetch(url, { ...options, headers: this.headers(headers), signal: stop.signal });
      if (res.ok) return { res, data: await (options.audio ? res.arrayBuffer() : res.json()) };
      const data = await res.json().catch(() => ({}));
      if (data.offline) throw new ApiError('No connection.'); // sw.js answers this when nothing else does
      throw new ApiError(data.error || `The server answered with error ${res.status}.`, {
        status: res.status,
        data,
        retryAfterSec: Number(res.headers.get('Retry-After') || data.retryAfterSec) || 0,
      });
    } catch (err) {
      if (err instanceof ApiError) throw err;
      throw new ApiError('No connection.');
    } finally {
      clearTimeout(timer);
    }
  }

  async json(path, { method = 'GET', body } = {}) {
    const { data } = await this.request(this.url(path), {
      method,
      timeoutMs: 20_000,
      ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
    });
    return data;
  }

  session() {
    return this.json();
  }

  async audio(url) {
    return (await this.request(url, { audio: true })).data;
  }

  comments() {
    return this.json('/comments');
  }

  async presence(details) {
    const beat = () => this.json('/presence', { method: 'POST', body: { ...details, clientId: this.client.id } });
    try {
      return await beat();
    } catch (err) {
      if (err.status !== 409) throw err;
      this.client.renewId();
      return beat();
    }
  }

  /** On closing the page. */
  leave() {
    if (!this.sessionId) return;
    fetch(this.url(`/presence?clientId=${encodeURIComponent(this.client.id)}`), {
      method: 'DELETE',
      headers: this.headers(),
      keepalive: true,
    }).catch(() => {});
  }

  async uploadTake(take) {
    const { data } = await this.request(this.url('/takes'), {
      method: 'POST',
      headers: {
        'Content-Type': 'audio/wav',
        'X-Idempotency-Key': take.idempotencyKey,
        'X-Performer-Name': encodeURIComponent(take.performerName || 'Friend'),
        'X-Track-Name': encodeURIComponent(take.trackName || 'Overdub'),
        'X-Start-Sec': String(take.punchInSec || 0),
        'X-Duration-Sec': String(take.durationSec || 0),
        'X-Offset-Ms': String(take.offsetMs || 0),
        'X-Sample-Rate': String(take.sampleRate || 48000),
        'X-Channels': String(take.channels || 1),
        'X-Aligned-Bar1': String(take.alignedToBar1 !== false),
      },
      body: take.wavBuffer,
    });
    return data;
  }

  /** Post a note. `wavBuffer` is the sound of a voice note and is stored first. */
  async postNote(payload, wavBuffer = null) {
    let audioKey;
    if (wavBuffer) {
      const { data } = await this.request(this.url('/voice-notes'), {
        method: 'POST',
        headers: { 'Content-Type': 'audio/wav', 'X-Idempotency-Key': payload.idempotencyKey },
        body: wavBuffer,
      });
      audioKey = data.audioKey;
    }
    return this.json('/comments', { method: 'POST', body: { ...payload, audioKey, clientId: this.client.id } });
  }
}

/** Save a WAV to the player's own device. */
export function saveWav(wavBuffer, name) {
  const url = URL.createObjectURL(new Blob([wavBuffer], { type: 'audio/wav' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `${name.replace(/[\\/:*?"<>|\s]+/g, '_')}.wav`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000); // iOS reads it after the click returns
}
