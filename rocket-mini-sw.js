/* Keeps Rocket Mini's own files on the device, so it opens without the internet. The rest of the site is left alone. */
const store = 'rocket-mini-4';
const files = [
  'rocket-mini.html', 'rocket-mini.css?v=1', 'rocket-mini.js?v=1', 'rocket-mini-core.mjs', 'rocket-mini.webmanifest', 'site.js?v=20261229', 'site.css?v=20270103', 'assets/fonts/jost-latin-wght-normal.woff2', 'assets/fonts/jetbrains-mono-latin-wght-normal.woff2',
  'rocket-render.js?v=20261229', 'rocket-files.js?v=20261229', 'rocketgpt-logo.svg', 'pwa-icon.svg', 'pwa-icon-192.png', 'apple-touch-icon.png',
  'assets/wllama/wllama.min.js', 'assets/pdfjs/pdf.min.mjs', 'assets/pdfjs/pdf.worker.min.mjs'
];
const kept = new Set(files.map((file) => new URL(file, self.registration.scope).href));
// The engine is large, and each browser needs only one of its two versions, so it is kept the first time it is used.
const engine = (url) => /\/assets\/wllama\/.*\.wasm$/.test(new URL(url).pathname);

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(store).then((cache) => cache.addAll(files.map((file) => new Request(file, { cache: 'reload' })))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (event) => {
  event.waitUntil(caches.keys().then((names) => Promise.all(names.filter((name) => name.startsWith('rocket-mini-') && name !== store).map((name) => caches.delete(name)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = request.url.split('#')[0];
  if (request.method !== 'GET') return;
  if (request.mode === 'navigate') {
    if (new URL(url).pathname.endsWith('/rocket-mini.html')) {
      event.respondWith(fetch(request).then((response) => {
        if (response.ok) { const copy = response.clone(); event.waitUntil(caches.open(store).then((cache) => cache.put('rocket-mini.html', copy))); }
        return response;
      }).catch(() => caches.match('rocket-mini.html', { cacheName: store })));
    }
    return;
  }
  if (!kept.has(url) && !engine(url)) return;
  event.respondWith(caches.open(store).then(async (cache) => {
    const saved = await cache.match(url);
    if (saved) return saved;
    const response = await fetch(request);
    if (response.ok) await cache.put(url, response.clone());
    return response;
  }));
});
