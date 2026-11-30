/* Cache only a generic offline document. Never cache account pages, API, photos or PDF. */
'use strict';
const CACHE = 'privetek-offline-v1';
const OFFLINE = '/account/offline';
const OFFLINE_CSS = '/account/assets/pwa.css';
const PAGES = new Set(['/account', '/account/', '/account/login', '/account/register', '/account/start']);
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(async cache => {
    for (const path of [OFFLINE, OFFLINE_CSS]) {
      const response = await fetch(path, {cache:'reload', credentials:'omit'});
      if (!response.ok) throw new Error('Offline resource unavailable');
      await cache.put(path, response);
    }
  }));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith('privetek-offline-') && key !== CACHE).map(key => caches.delete(key)))));
});
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (event.request.method === 'GET' && url.origin === self.location.origin && url.pathname === OFFLINE_CSS && !url.search) {
    event.respondWith(fetch(event.request).catch(() => caches.open(CACHE).then(cache => cache.match(OFFLINE_CSS))));
    return;
  }
  if (event.request.method !== 'GET' || event.request.mode !== 'navigate' || url.origin !== self.location.origin || !PAGES.has(url.pathname)) return;
  event.respondWith(fetch(event.request).catch(async () => {
    const cached = await caches.open(CACHE).then(cache => cache.match(OFFLINE));
    return cached || new Response('Нет соединения. Подключитесь к интернету и откройте кабинет.', {status:503, headers:{'Content-Type':'text/plain; charset=utf-8'}});
  }));
});
