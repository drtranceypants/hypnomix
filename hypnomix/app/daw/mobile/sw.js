/**
 * Service worker for the HypnoDAW phone page.
 * It keeps a copy of the page itself, so the page opens without a connection and you can record; takes wait in
 * the page's own upload queue (js/offline-queue.js) until the connection is back AND the page is open.
 * It does not keep the session, its backing tracks or anything else from /api/, and it does not upload in the
 * background (iPhones have no such feature).
 *
 * Changed any file listed here? Raise the number in CACHE_NAME.
 */
const CACHE_NAME = 'hypnodaw-mobile-shell-v7';
const SHELL_ASSETS = [
  './mobile.html',
  './mobile.css',
  './mobile.js',
  './manifest.json',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './js/audio-engine.js',
  './js/collab-api.js',
  './js/wav-encoder.js',
  './js/recorder-worklet.js',
  './js/offline-queue.js',
];
const pathOf = (asset) => new URL(asset, self.location).pathname;
const PAGE_PATH = pathOf('./mobile.html');
const PAGE_ALIAS = pathOf('./mobile'); // Cloudflare Pages sends /mobile.html on to /mobile
const SHELL_PATHS = new Set([...SHELL_ASSETS.map(pathOf), PAGE_ALIAS]);

/**
 * Fetch a file to keep. Browsers refuse to open a page from a saved copy that came through a redirect, so such a
 * copy is remade without that mark; otherwise the page would not open offline.
 */
async function fetchToKeep(path, options) {
  const response = await fetch(path, options);
  if (!response.ok || !response.redirected) return response;
  return new Response(await response.blob(), { status: 200, headers: response.headers });
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) =>
        Promise.all(
          SHELL_ASSETS.map(pathOf).map(async (path) => {
            const response = await fetchToKeep(path, { cache: 'reload' });
            if (!response.ok) throw new Error(`Could not save ${path}`); // all or nothing: try again next visit
            await cache.put(path, response);
          })
        )
      )
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys.filter((key) => key.startsWith('hypnodaw-mobile-') && key !== CACHE_NAME).map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

/** The saved copy at once, and a fresh one fetched for next time. */
async function shellFile(event, url) {
  const path = url.pathname === PAGE_ALIAS ? PAGE_PATH : url.pathname; // one copy, without the session id
  const cache = await caches.open(CACHE_NAME);
  // A share link is mobile.html?session=…: ignoreSearch finds the saved page, and the page still sees its address
  const cached = await cache.match(path, { ignoreSearch: true });
  const fresh = fetchToKeep(path).then(async (response) => {
    if (response.ok) await cache.put(path, response.clone());
    return response;
  });
  if (!cached) return fresh;
  event.waitUntil(fresh.catch(() => {}));
  return cached;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.startsWith('/api/')) {
    // Always live and never saved: passcodes, private audio, who is here
    event.respondWith(
      fetch(request).catch(
        () =>
          new Response(JSON.stringify({ error: 'No connection.', offline: true }), {
            status: 503,
            headers: { 'Content-Type': 'application/json; charset=utf-8' },
          })
      )
    );
    return;
  }
  if (SHELL_PATHS.has(url.pathname)) event.respondWith(shellFile(event, url));
});
