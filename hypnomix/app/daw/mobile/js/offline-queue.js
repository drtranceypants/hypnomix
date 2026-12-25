/**
 * Upload queue for takes and notes (HypnoDAW Collab and its phone page).
 * Everything is saved in the browser's own database (IndexedDB) first and removed only once the session has it,
 * so a lost connection, a closed page or a refused upload never costs a take.
 *
 * - `idempotencyKey`: one per take or note, the same on every try. The server stores each key once.
 * - `status`: 'queued' (will be sent) or 'failed_permanent' (the server said no for good: kept for the player
 *   to save or retry, but not sent again by itself).
 * - `isPersistent`: false when the browser wouldn't save it (private window, full disk). It is then only in
 *   this page's memory and is lost when the page closes, so say so.
 * - Passcodes are never stored here. Uploads use the one the page holds in memory.
 */

const DB_NAME = 'hypnodaw-collab-offline-v1';
const STORE_NAME = 'pendingUploads';
const DB_VERSION = 2;
const WAIT_AFTER_LIMIT_MS = 5 * 60_000;

/** Older entries had no status and could hold a passcode. */
function upgradeEntry({ passcode, ...entry }) {
  return { ...entry, status: entry.status || 'queued', idempotencyKey: entry.idempotencyKey || entry.id };
}

function openOfflineDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    let gaveUp = false;
    req.onupgradeneeded = () => {
      const db = req.result;
      const store = db.objectStoreNames.contains(STORE_NAME)
        ? req.transaction.objectStore(STORE_NAME)
        : db.createObjectStore(STORE_NAME, { keyPath: 'id' });
      for (const name of Array.from(store.indexNames)) store.deleteIndex(name);
      // Counting and ordering use these indexes, so they never load any audio
      store.createIndex('byStatus', ['status', 'createdAt']);
      store.createIndex('bySession', ['sessionId', 'status', 'createdAt']);
      store.openCursor().onsuccess = (event) => {
        const cursor = event.target.result;
        if (!cursor) return;
        cursor.update(upgradeEntry(cursor.value));
        cursor.continue();
      };
    };
    req.onsuccess = () => {
      const db = req.result;
      if (gaveUp) return db.close();
      db.onversionchange = () => db.close(); // let a newer page upgrade it
      return resolve(db);
    };
    req.onerror = () => reject(req.error || new Error('The browser could not open its storage.'));
    req.onblocked = () => {
      gaveUp = true;
      reject(new Error('Another open tab is using the older version of this page.'));
    };
  });
}

function requestResult(req) {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

/** Resolves when the change is really on disk. A full disk ends in `abort`, not in `error`. */
function transactionDone(tx) {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error || new Error('The browser could not save it.'));
    tx.onabort = () => reject(tx.error || new Error('The browser stopped saving it.'));
  });
}

function randomPart() {
  return Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, '0')).join('');
}

/** Will the server never accept this, however often it is sent? */
export function isPermanentFailure(status) {
  // 401/403: needs the passcode. 408/425/429: too early. 409: somebody else was saving.
  return status >= 400 && status < 500 && ![401, 403, 408, 409, 425, 429].includes(status);
}

export class OfflineTakeQueue {
  constructor({ useMemory = false } = {}) {
    this._memoryOnly = Boolean(useMemory || typeof indexedDB === 'undefined');
    this._mem = new Map(); // what the browser wouldn't save
    this._db = null;
    this._flushing = null;
    this._again = false;
    this._waitUntil = 0;
    this._cleanup = null;
  }

  /** False once anything had to be kept in memory only. */
  get isPersistent() {
    return !this._memoryOnly && this._mem.size === 0;
  }

  async _getDb() {
    if (this._memoryOnly) return null;
    if (!this._db) {
      this._db = openOfflineDb().then((db) => {
        db.onclose = () => { this._db = null; };
        return db;
      });
    }
    try {
      return await this._db;
    } catch {
      this._db = null; // try again next time
      return null;
    }
  }

  async _store(mode, use) {
    const run = async () => {
      const db = await this._getDb();
      if (!db) return null;
      const tx = db.transaction(STORE_NAME, mode);
      const done = transactionDone(tx);
      done.catch(() => {}); // awaited below; this only stops an "unhandled" warning if use() fails first
      const value = await use(tx.objectStore(STORE_NAME));
      if (mode === 'readwrite') await done;
      return { value };
    };
    try {
      return await run();
    } catch (err) {
      if (err?.name !== 'InvalidStateError') throw err;
      this._db = null; // the connection was closed (iOS does this in the background): open it again
      return run();
    }
  }

  async _put(entry) {
    let saved = null;
    try {
      saved = await this._store('readwrite', (store) => { store.put({ ...entry, isPersistent: true }); });
    } catch {
      // Out of space, or storage is off. Keep it in memory rather than lose it.
    }
    entry.isPersistent = Boolean(saved);
    if (saved) this._mem.delete(entry.id);
    else this._mem.set(entry.id, entry);
    return entry;
  }

  _newEntry(kind, item) {
    const id = String(item.id || `${kind === 'take' ? 'take' : 'note'}_${Date.now()}_${randomPart()}`);
    return {
      id,
      kind,
      sessionId: String(item.sessionId || ''),
      idempotencyKey: String(item.idempotencyKey || id),
      status: 'queued',
      attempts: 0,
      lastError: '',
      createdAt: item.createdAt || new Date().toISOString(),
    };
  }

  async enqueueTake(item) {
    // Ask the browser not to clear this under storage pressure. It may say no; that is fine.
    if (!this._memoryOnly && typeof navigator !== 'undefined') navigator.storage?.persist?.().catch(() => {});
    return this._put({
      ...this._newEntry('take', item),
      performerName: String(item.performerName || 'Bandmate'),
      trackName: String(item.trackName || 'Overdub'),
      notes: String(item.notes || ''),
      punchInSec: Number(item.punchInSec) || 0,
      durationSec: Number(item.durationSec) || 0,
      offsetMs: Number(item.offsetMs) || 0,
      sampleRate: Number(item.sampleRate) || 48000,
      channels: Number(item.channels) || 1,
      alignedToBar1: item.alignedToBar1 !== false,
      wavBytes: item.wavBuffer ? new Uint8Array(item.wavBuffer.slice(0)) : new Uint8Array(0),
    });
  }

  /** A note, marker or rating. `wavBuffer` is the sound of a voice note. */
  async enqueueComment(item) {
    const entry = this._newEntry('comment', { ...item, idempotencyKey: item.idempotencyKey || item.payload?.idempotencyKey });
    entry.payload = { ...item.payload, idempotencyKey: entry.idempotencyKey };
    if (item.wavBuffer) entry.wavBytes = new Uint8Array(item.wavBuffer.slice(0));
    return this._put(entry);
  }

  _memItems(sessionId, status) {
    return [...this._mem.values()].filter((x) => (!sessionId || x.sessionId === sessionId) && x.status === status);
  }

  /** Index and key range for one status, in one session or (without an id) in all of them. */
  _range(store, sessionId, status) {
    const start = sessionId ? [sessionId, status] : [status];
    return [store.index(sessionId ? 'bySession' : 'byStatus'), IDBKeyRange.bound(start, [...start, []])];
  }

  /** How many are waiting. Reads the index only, never the audio. */
  async count(sessionId = '', status = 'queued') {
    const stored = await this._store('readonly', (store) => {
      const [index, range] = this._range(store, sessionId, status);
      return requestResult(index.count(range));
    }).catch(() => null);
    return (stored?.value || 0) + this._memItems(sessionId, status).length;
  }

  /** Ids in the order they were made, without loading any audio. */
  async _ids(sessionId, status) {
    const stored = await this._store('readonly', (store) => {
      const [index, range] = this._range(store, sessionId, status);
      return requestResult(index.getAllKeys(range));
    }).catch(() => null);
    return [...(stored?.value || []), ...this._memItems(sessionId, status).map((x) => x.id)];
  }

  async get(id) {
    if (this._mem.has(id)) return this._mem.get(id);
    const stored = await this._store('readonly', (store) => requestResult(store.get(id))).catch(() => null);
    return stored?.value || null;
  }

  /** Everything still here for a session, one at a time and without the audio: { ...entry, bytes }. */
  async summaries(sessionId = '') {
    const out = [];
    for (const status of ['queued', 'failed_permanent']) {
      for (const id of await this._ids(sessionId, status)) {
        const entry = await this.get(id);
        if (!entry) continue;
        const { wavBytes, ...rest } = entry;
        out.push({ ...rest, bytes: wavBytes?.byteLength || 0 });
      }
    }
    return out;
  }

  async removePending(id) {
    this._mem.delete(id);
    await this._store('readwrite', (store) => { store.delete(id); });
  }

  /** Send something again that the server had refused. */
  async retry(id) {
    const entry = await this.get(id);
    if (!entry) return;
    await this._put({ ...entry, status: 'queued' });
    this._waitUntil = 0;
  }

  /**
   * Send what is waiting, oldest first, one at a time.
   * `uploadTake(item)` and `postComment(item)` throw on failure; the error's `status` (HTTP) decides what happens:
   * none or 5xx = try later, 401/403 = stop and ask for the passcode, 429 = stop and wait, other 4xx = never.
   */
  flush(options = {}) {
    if (this._flushing) {
      this._again = true; // something may have been added since: go round once more
      return this._flushing;
    }
    this._flushing = this._flushAll(options).finally(() => { this._flushing = null; });
    return this._flushing;
  }

  async _flushAll({ sessionId = '', uploadTake, postComment, onProgress, force = false }) {
    const result = { uploaded: 0, failed: 0, needsPasscode: false, waiting: false };
    const tried = new Set();
    if (!force && Date.now() < this._waitUntil) result.waiting = true;
    else {
      do {
        this._again = false;
        for (const id of await this._ids(sessionId, 'queued')) {
          if (tried.has(id)) continue;
          tried.add(id);
          const stop = await this._sendOne(id, { uploadTake, postComment, onProgress, result });
          if (stop) {
            this._again = false;
            break;
          }
        }
      } while (this._again);
    }
    result.remaining = await this.count(sessionId);
    return result;
  }

  async _sendOne(id, { uploadTake, postComment, onProgress, result }) {
    const item = await this.get(id);
    const send = item?.kind === 'take' ? uploadTake : postComment;
    if (!item || typeof send !== 'function') return false;
    const { wavBytes } = item;
    const wavBuffer = wavBytes
      ? wavBytes.buffer.slice(wavBytes.byteOffset, wavBytes.byteOffset + wavBytes.byteLength)
      : null;
    let reply;
    try {
      reply = await send({ ...item, wavBuffer });
    } catch (err) {
      const status = Number(err?.status) || 0;
      item.attempts = (item.attempts || 0) + 1;
      item.lastError = String(err?.message || err || 'Upload error');
      if (isPermanentFailure(status)) item.status = 'failed_permanent';
      await this._put(item);
      result.failed += 1;
      onProgress?.({ status: item.status === 'queued' ? 'failed' : 'failed_permanent', item, error: item.lastError });
      if (status === 401 || status === 403) result.needsPasscode = true;
      if (status === 429) this._waitUntil = Date.now() + (Number(err.retryAfterSec) * 1000 || WAIT_AFTER_LIMIT_MS);
      return status === 401 || status === 403 || status === 429;
    }
    // Not being able to remove it is harmless: it is sent again and the server recognises the key.
    await this.removePending(id).catch(() => {});
    result.uploaded += 1;
    onProgress?.({ status: 'uploaded', item, reply });
    return false;
  }

  /** Run `sync` when the connection returns, and every so often while something is waiting. */
  attachAutoSync({ sync, intervalMs = 20_000 }) {
    this._cleanup?.();
    const trigger = async () => {
      if (typeof navigator !== 'undefined' && navigator.onLine === false) return;
      if (await this.count()) await sync();
    };
    const timer = setInterval(() => trigger().catch(() => {}), Math.max(5000, intervalMs));
    this._cleanup = () => clearInterval(timer);
    return this._cleanup;
  }
}
